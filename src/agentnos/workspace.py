"""Private Git-HEAD snapshots; never change the original repository.

Copy isolation is not privilege isolation. Configured agents and checks are trusted
processes and need an external sandbox when their code is not trusted.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID, uuid4

from .adapters.process import environment, execute

MAX_FILES = 3000
MAX_FILE = 8 * 1024 * 1024
MAX_TREE = 64 * 1024 * 1024
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}
BLOCKED_COMPONENTS = {".git", ".claude", ".codex", ".mcp.json"}


class WorkspaceError(RuntimeError):
    """A snapshot cannot be trusted or is outside operator-approved scope."""


def valid_id(value: str) -> str:
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("Invalid run or snapshot ID")
    return value


def safe_path(value: str) -> str:
    """Portable relative paths only; exclude executable provider configs and secrets."""
    if (not isinstance(value, str) or not value or len(value) > 512 or
            any(ord(c) < 32 for c in value) or any(c in value for c in '\\:<>"|?*')):
        raise WorkspaceError("Invalid relative file path")
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or not path.parts:
        raise WorkspaceError("Noncanonical relative file path")
    for part in path.parts:
        lower = part.casefold()
        if (part in {".", ".."} or part.endswith((" ", ".")) or
                part.split(".")[0].upper() in RESERVED or lower in BLOCKED_COMPONENTS or
                lower == ".env" or (lower.startswith(".env.") and lower != ".env.example")):
            raise WorkspaceError("Disallowed file path")
    return value


def private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not _directory(path.lstat()):
        raise WorkspaceError("Expected a private directory")
    if os.name == "posix" and (path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077):
        raise WorkspaceError("Private state directory requires owner-only permissions (0700)")
    return path.resolve()


def _regular(info: os.stat_result) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
            not getattr(info, "st_file_attributes", 0) & 0x400)


def _directory(info: os.stat_result) -> bool:
    return stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400


Manifest = dict[str, dict[str, Any]]


def manifest(root: Path) -> Manifest:
    """Bound resources, reject links/special files and portable-name collisions."""
    if not _directory(root.lstat()):
        raise WorkspaceError("Invalid snapshot root")
    files: Manifest = {}
    seen: set[str] = set()
    size = 0
    entries = 0
    for current, dirs, names in os.walk(root, followlinks=False,
                                       onerror=lambda exc: (_ for _ in ()).throw(exc)):
        for name in sorted(dirs + names):
            file = Path(current) / name
            relative = safe_path(file.relative_to(root).as_posix())
            folded = relative.casefold()
            entries += 1
            if entries > MAX_FILES * 2 or folded in seen:
                raise WorkspaceError("Too many entries or case-insensitive collision")
            seen.add(folded)
            info = file.lstat()
            if name in dirs:
                if not _directory(info):
                    raise WorkspaceError("Directory links and junctions are forbidden")
                continue
            if not _regular(info) or info.st_size > MAX_FILE:
                raise WorkspaceError("Links, special files and oversized files are forbidden")
            if len(files) >= MAX_FILES or size + info.st_size > MAX_TREE:
                raise WorkspaceError("Snapshot resource limit exceeded")
            with file.open("rb") as stream:
                raw = stream.read(MAX_FILE + 1)
            if len(raw) != info.st_size:
                raise WorkspaceError("Snapshot changed during inspection")
            size += len(raw)
            files[relative] = {
                "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
                "executable": bool(info.st_mode & 0o111) if os.name == "posix" else False,
            }
    return dict(sorted(files.items()))


def digest(entries: Manifest) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def changes(before: Manifest, after: Manifest) -> list[dict[str, Any]]:
    return [{"path": path, "kind": ("added" if path not in before else
                                  "deleted" if path not in after else "modified"),
             "before": before.get(path), "after": after.get(path)}
            for path in sorted(before.keys() | after.keys())
            if before.get(path) != after.get(path)]


def enforce_scope(diff: list[dict[str, Any]], allowed: tuple[str, ...]) -> None:
    for change in diff:
        path = change["path"]
        if not any(path == prefix or path.startswith(prefix + "/") for prefix in allowed):
            raise WorkspaceError("Candidate changed a file outside approved scope")
        if path.casefold().split("/")[-1] in {"agents.md", "claude.md", "claude.local.md"}:
            raise WorkspaceError("Candidate changed agent instructions")


@dataclass(frozen=True, slots=True)
class Snapshot:
    id: str
    digest: str

    def __post_init__(self):
        valid_id(self.id)
        if not re.fullmatch(r"[0-9a-f]{64}", self.digest):
            raise WorkspaceError("Invalid snapshot digest")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Snapshot:
        return cls(data["id"], data["digest"])


def _git_environment() -> dict[str, str]:
    return {**environment(), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_REPLACE_OBJECTS": "1"}


def git_command(source: Path, *args: str, limit: int = MAX_TREE + 4 * 1024 * 1024):
    return execute(["git", *args], cwd=source, env=_git_environment(), timeout=60,
                   output_limit=limit)


def git_output(source: Path, *args: str, limit: int = MAX_TREE + 4 * 1024 * 1024) -> bytes:
    result = git_command(source, *args, limit=limit)
    if result.returncode != 0:
        raise WorkspaceError("Git command failed")
    return result.stdout


class Workspace:
    def __init__(self, root: Path):
        self.root = private_dir(root)
        self.snapshots = private_dir(self.root / "snapshots")
        self.scratch = private_dir(self.root / "scratch")

    def source(self, repo: Path) -> tuple[str, Snapshot]:
        repo = repo.resolve()
        top = Path(os.fsdecode(git_output(repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
        if self.root.is_relative_to(top):
            raise WorkspaceError("State directory must be outside the source repository")
        repo = top
        commit = git_output(repo, "rev-parse", "--verify", "HEAD^{commit}", limit=1024).decode().strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise WorkspaceError("Invalid Git commit")
        # Validate exact tracked blobs rather than allowing archive export-ignore
        # or export-subst to silently drop or replace tracked content.
        tracked: dict[str, tuple[str, str]] = {}
        raw = git_output(repo, "ls-tree", "--full-tree", "-r", "-z", commit)
        for item in raw.split(b"\x00"):
            if not item:
                continue
            meta, name = item.split(b"\t", 1)
            mode, kind, sha = meta.decode("ascii").split()
            path = safe_path(name.decode("utf-8"))
            if kind != "blob" or mode not in {"100644", "100755"}:
                raise WorkspaceError("Symlinks and submodules are unsupported")
            tracked[path] = (mode, sha)
        if len(tracked) > MAX_FILES:
            raise WorkspaceError("Too many tracked files")
        with TemporaryDirectory(dir=self.scratch, prefix="source-") as dirname:
            root = Path(dirname)
            total = 0
            for name, (mode, sha) in tracked.items():
                size = int(git_output(repo, "cat-file", "-s", sha, limit=1024))
                if size < 0 or size > MAX_FILE or total + size > MAX_TREE:
                    raise WorkspaceError("Tracked blob size limit exceeded")
                raw = git_output(repo, "cat-file", "blob", sha, limit=max(1, size))
                hash_fn = hashlib.sha1 if len(sha) == 40 else hashlib.sha256
                if (len(raw) != size or hash_fn(f"blob {size}\0".encode() + raw).hexdigest() != sha):
                    raise WorkspaceError("Tracked blob identity mismatch")
                total += size
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open("xb") as stream:
                    stream.write(raw)
                if os.name == "posix":
                    file.chmod(0o755 if mode == "100755" else 0o644)
            return commit, self.save(root)

    def save(self, source: Path) -> Snapshot:
        before = manifest(source)
        snapshot = Snapshot(str(uuid4()), digest(before))
        destination = self.snapshots / snapshot.id
        destination.mkdir(mode=0o700)
        try:
            self._copy_files(source, destination, before)
            if digest(manifest(destination)) != snapshot.digest:
                raise WorkspaceError("Snapshot changed while copying")
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        return snapshot

    def inspect(self, snapshot: Snapshot) -> Manifest:
        entries = manifest(self.snapshots / snapshot.id)
        if digest(entries) != snapshot.digest:
            raise WorkspaceError("Snapshot digest mismatch")
        return entries

    def checkout(self, snapshot: Snapshot, destination: Path) -> None:
        entries = self.inspect(snapshot)
        if any(destination.iterdir()):
            raise WorkspaceError("Workspace must be empty")
        self._copy_files(self.snapshots / snapshot.id, destination, entries)
        if digest(manifest(destination)) != snapshot.digest:
            raise WorkspaceError("Snapshot changed while checking out")

    @staticmethod
    def _copy_files(source: Path, destination: Path, entries: Manifest) -> None:
        for name in entries:
            file = destination / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with (source / name).open("rb") as inp, file.open("xb") as out:
                shutil.copyfileobj(inp, out, 65536)
            if os.name == "posix":
                file.chmod(0o755 if entries[name]["executable"] else 0o644)

    def diff(self, baseline: Snapshot, candidate: Snapshot) -> bytes:
        """Human-readable Git no-index diff; not an automatic apply instruction."""
        with TemporaryDirectory(dir=self.scratch, prefix="diff-") as dirname:
            root = Path(dirname)
            for name, ref in (("baseline", baseline), ("candidate", candidate)):
                directory = root / name
                directory.mkdir()
                self.checkout(ref, directory)
            result = git_command(root, "diff", "--no-index", "--no-ext-diff",
                                 "--no-textconv", "--binary", "--", "baseline", "candidate",
                                 limit=8 * 1024 * 1024)
            if result.returncode not in {0, 1}:
                raise WorkspaceError("Git diff failed")
            return result.stdout

    def export(self, snapshot: Snapshot, destination: Path) -> None:
        destination.mkdir(mode=0o700, parents=False, exist_ok=False)
        try:
            self.checkout(snapshot, destination)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise
