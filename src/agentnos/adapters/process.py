"""Bounded subprocess transport. This is not an operating-system sandbox."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence

from ..ports import AgentFailure

MAX_OUTPUT = 1_000_000
BASE_ENV_KEYS = frozenset({"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP"})


def strict_json(raw: bytes | str) -> Any:
    """Reject duplicate keys and non-standard numbers at transport boundaries."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid(_):
        raise ValueError("invalid JSON number")

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("non-finite JSON number")
        return number

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid, parse_float=finite)


def environment(allowlist: Sequence[str] = ()) -> dict[str, str]:
    names = BASE_ENV_KEYS | set(allowlist)
    if os.name == "nt":
        names = {name.upper() for name in names}
        return {k: v for k, v in os.environ.items() if k.upper() in names}
    return {k: v for k, v in os.environ.items() if k in names}


def resolve_executable(name: str, cwd: Path, env: Mapping[str, str]) -> str:
    """Resolve operator commands in the effect's cwd, not the launcher's cwd.

    Search only the configured PATH (including explicit relative entries
    normalized against cwd). On Windows, absolute candidate paths avoid
    shutil.which implicitly searching the launcher's current directory.
    """
    cwd = cwd.resolve()
    path_value = env.get("PATH", os.defpath)
    directories = [str((cwd / entry).resolve()) if not Path(entry).is_absolute()
                   else entry for entry in path_value.split(os.pathsep)]
    if Path(name).is_absolute() or os.path.dirname(name):
        candidates = [cwd / name]
    else:
        candidates = [Path(directory) / name for directory in directories]
    for candidate in candidates:
        if not candidate.is_absolute():
            continue
        variants = [candidate]
        # Python 3.11's which() does not expand PATHEXT for explicit paths.
        # Expand it ourselves so native Windows commands behave consistently.
        if os.name == "nt":
            extensions = [ext for ext in env.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")
                          if ext.startswith(".") and ext[1:].isalnum()]
            if candidate.suffix.casefold() not in {ext.casefold() for ext in extensions}:
                variants.extend(Path(str(candidate) + ext) for ext in extensions)
        for variant in variants:
            executable = shutil.which(str(variant), path=os.pathsep.join(directories))
            if executable:
                resolved = str(Path(executable).resolve())
                if Path(resolved).suffix.lower() in {".cmd", ".bat", ".ps1"}:
                    raise AgentFailure("Use a native executable, not a shell script launcher")
                return resolved
    raise AgentFailure("Configured executable unavailable")


@dataclass(frozen=True, slots=True)
class ProcessResult:
    returncode: int
    stdout: bytes
    elapsed_seconds: float


def execute(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str],
            payload: bytes = b"", timeout: float = 120,
            output_limit: int = MAX_OUTPUT) -> ProcessResult:
    """Bound wall time and bytes retained in memory; never invoke a shell.

    POSIX process groups are terminated on timeout/overflow. Windows only
    guarantees termination of the direct child; external isolation is required.
    """
    if not argv or not math.isfinite(timeout) or timeout <= 0 or output_limit < 1:
        raise AgentFailure("Invalid process limits")
    executable = resolve_executable(argv[0], cwd, env)
    start = time.monotonic()
    try:
        process = subprocess.Popen(
            [executable, *argv[1:]], cwd=cwd, env=dict(env), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False,
            start_new_session=os.name == "posix",
        )
    except (OSError, ValueError) as exc:
        raise AgentFailure("Unable to launch configured executable") from exc

    chunks: list[bytes] = []
    overflow = threading.Event()
    finished = threading.Event()
    io_error = threading.Event()

    def read_output():
        size = 0
        try:
            assert process.stdout is not None
            while True:
                data = process.stdout.read1(65536)
                if not data:
                    break
                size += len(data)
                if size > output_limit:
                    overflow.set()
                    break
                chunks.append(data)
        except OSError:
            io_error.set()
        finally:
            finished.set()
            if process.stdout is not None:
                process.stdout.close()

    def send_input():
        try:
            assert process.stdin is not None
            process.stdin.write(payload)
            process.stdin.close()
        except (OSError, ValueError):
            pass
        finally:
            if process.stdin is not None and not process.stdin.closed:
                process.stdin.close()

    reader = threading.Thread(target=read_output, daemon=True)
    writer = threading.Thread(target=send_input, daemon=True)
    reader.start()
    writer.start()
    failure = None
    try:
        while True:
            if overflow.is_set():
                failure = "Process output limit exceeded"
                break
            if io_error.is_set():
                failure = "Process output read failed"
                break
            if time.monotonic() - start >= timeout:
                failure = "Process timed out"
                break
            if process.poll() is not None and finished.is_set():
                # Recheck flags after EOF/exit to avoid an overflow race.
                if overflow.is_set() or io_error.is_set():
                    failure = "Process output limit or read failure"
                    break
                return ProcessResult(process.returncode, b"".join(chunks), time.monotonic() - start)
            finished.wait(0.01) if not finished.is_set() else time.sleep(0.01)
    finally:
        # Also on cancellation/KeyboardInterrupt. Do not block indefinitely on
        # pipe handles inherited by descendants.
        if os.name == "posix" or failure or process.poll() is None or not finished.is_set():
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        reader.join(timeout=0.2)
        writer.join(timeout=0.2)
    raise AgentFailure(failure or "Process failed")
