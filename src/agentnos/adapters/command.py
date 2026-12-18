"""Opt-in, operator-configured subprocess adapter for JSON-speaking agents.

The configured executable is trusted code. This adapter is not an OS sandbox.
It never executes code or commands returned by a model.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from ..domain import AgentRequest, ContractError, require_fields, require_texts
from ..ports import AgentFailure

MAX_RESPONSE_BYTES = 1_000_000
MAX_TIMEOUT_SECONDS = 3600
BASE_ENV_KEYS = frozenset({"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP"})


@dataclass(frozen=True, slots=True)
class CommandConfig:
    argv: tuple[str, ...]
    timeout_seconds: float = 120
    env_allowlist: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not isinstance(self.argv, tuple)
            or not self.argv
            or not isinstance(self.argv[0], str)
            or not self.argv[0].strip()
            or len(self.argv) > 64
            or any(not isinstance(arg, str) or len(arg) > 16_000 or "\x00" in arg for arg in self.argv)
        ):
            raise ContractError("argv must contain a valid executable and argument list")
        timeout = self.timeout_seconds
        if (type(timeout) not in (int, float) or not math.isfinite(timeout)
                or not 0 < timeout <= MAX_TIMEOUT_SECONDS):
            raise ContractError("timeout_seconds must be positive and at most 3600")
        if not isinstance(self.env_allowlist, tuple):
            raise ContractError("env_allowlist must be an immutable tuple")
        if any("=" in name or "\x00" in name for name in
               require_texts(list(self.env_allowlist), "env_allowlist")):
            raise ContractError("Invalid environment variable name")

    @classmethod
    def from_dict(cls, value: Any) -> CommandConfig:
        data = require_fields(value, required={"argv"}, optional={"timeout_seconds", "env_allowlist"})
        if not isinstance(data["argv"], list):
            raise ContractError("argv must be a JSON array, not a shell command string")
        return cls(
            tuple(data["argv"]),
            data.get("timeout_seconds", 120),
            require_texts(data.get("env_allowlist", []), "env_allowlist"),
        )



class CommandBackend:
    """Call a trusted command without a shell; communicate only by versioned JSON."""

    def __init__(self, config: CommandConfig, *, cwd: Path) -> None:
        self._config = config
        self._cwd = cwd.resolve()

    def invoke(self, request: AgentRequest) -> dict[str, Any]:
        names = BASE_ENV_KEYS | set(self._config.env_allowlist)
        env = {name: value for name, value in os.environ.items() if name in names}
        # A source checkout may be used with an explicitly allowed PYTHONPATH.
        payload = json.dumps(asdict(request), ensure_ascii=False).encode("utf-8")
        try:
            result = subprocess.run(
                self._config.argv,
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                shell=False,
                timeout=self._config.timeout_seconds,
                cwd=self._cwd,
                env=env,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            raise AgentFailure("Configured command failed or timed out") from exc
        if result.returncode != 0:
            raise AgentFailure("Configured command returned a nonzero exit code")
        if len(result.stdout) > MAX_RESPONSE_BYTES:
            raise AgentFailure("Agent response exceeds size limit")
        try:
            output = json.loads(result.stdout.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise AgentFailure("Configured command returned malformed JSON") from exc
        if not isinstance(output, dict):
            raise AgentFailure("Agent must return a JSON object")
        return output
