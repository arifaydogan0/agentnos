"""Strict operator-owned configuration for durable workflows."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any
from .adapters.command import CommandConfig
from .adapters.providers import ProviderConfig
from .domain import ContractError, MAX_REVISIONS, Role, require_fields, require_texts
from .workspace import safe_path

MAX_CHECKS = 16


@dataclass(frozen=True, slots=True)
class Settings:
    roles: dict[Role, CommandConfig | ProviderConfig | None]
    checks: tuple[CommandConfig, ...]
    allowed_paths: tuple[str, ...]
    max_revisions: int
    max_calls: int
    deadline_seconds: float

    @property
    def external(self) -> bool:
        return any(backend is not None for backend in self.roles.values()) or bool(self.checks)

    @classmethod
    def from_dict(cls, value: Any) -> Settings:
        data = require_fields(value, required={"roles", "checks", "allowed_paths"},
                              optional={"max_revisions", "max_calls", "deadline_seconds"})
        roles = require_fields(data["roles"], required={role.value for role in Role})
        backends: dict[Role, CommandConfig | ProviderConfig | None] = {}
        for role in Role:
            spec = roles[role.value]
            if not isinstance(spec, dict):
                raise ContractError("Invalid role specification")
            if spec == {"provider": "mock"}:
                backends[role] = None
            elif spec.get("provider") == "command":
                backends[role] = CommandConfig.from_dict({k: v for k, v in spec.items() if k != "provider"})
            else:
                backends[role] = ProviderConfig.from_dict(spec)
        mock_count = sum(backend is None for backend in backends.values())
        if 0 < mock_count < len(Role):
            raise ContractError("Mock roles cannot be mixed with real agents")
        checks = data["checks"]
        if not isinstance(checks, list) or len(checks) > MAX_CHECKS:
            raise ContractError("Invalid verification checks")
        if not checks and any(backend is not None for backend in backends.values()):
            raise ContractError("External workflows need at least one independent check")
        paths = tuple(safe_path(path) for path in require_texts(
            data["allowed_paths"], "allowed_paths", nonempty=True))
        revisions = data.get("max_revisions", 2)
        calls = data.get("max_calls", 1 + 2 * (revisions + 1) if type(revisions) is int else 0)
        seconds = data.get("deadline_seconds", 1800)
        if type(revisions) is not int or not 0 <= revisions <= MAX_REVISIONS:
            raise ContractError("Invalid revision budget")
        if type(calls) is not int or not 1 <= calls <= 1 + 2 * (MAX_REVISIONS + 1):
            raise ContractError("Invalid call budget")
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 86400:
            raise ContractError("Invalid workflow deadline")
        return cls(backends, tuple(CommandConfig.from_dict(check) for check in checks), paths,
                   revisions, calls, seconds)
