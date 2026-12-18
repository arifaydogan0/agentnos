"""SQLite-backed compare-and-swap state store with versioned schema."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import stat
from typing import Any

from .workflow import WorkflowError
from .workspace import private_dir, valid_id

SCHEMA_VERSION = 1


class SqliteStore:
    def __init__(self, directory: Path):
        self.directory = private_dir(directory)
        self.path = self.directory / "runs.sqlite3"
        if self.path.exists() or self.path.is_symlink():
            info = self.path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                    getattr(info, "st_file_attributes", 0) & 0x400):
                raise WorkflowError("State database must be a regular private file")
        # Create private file before SQLite opens it. Existing DB must be private.
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.close(fd)
        if os.name == "posix" and (
            self.path.stat().st_uid != os.getuid() or self.path.stat().st_mode & 0o077
        ):
            raise WorkflowError("State database must be private")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, "
                    "revision INTEGER NOT NULL CHECK(revision >= 0), "
                    "created REAL NOT NULL, state TEXT NOT NULL)"
                )
                db.execute("PRAGMA user_version=1")
            elif version != SCHEMA_VERSION:
                raise WorkflowError("Unsupported state database version")
            db.commit()

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            yield db
        finally:
            db.close()

    @staticmethod
    def _encode(state: dict[str, Any]) -> str:
        return json.dumps(state, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    @staticmethod
    def _decode(raw: str, run_id: str) -> dict[str, Any]:
        state = json.loads(raw)
        if not isinstance(state, dict) or state.get("schema_version") != 1 or state.get("run_id") != run_id:
            raise WorkflowError("Unsupported or corrupted workflow state")
        return state

    def create(self, state: dict[str, Any]) -> None:
        run_id = valid_id(state["run_id"])
        with self._connection() as db:
            db.execute("INSERT INTO runs(id, revision, created, state) VALUES(?, 0, ?, ?)",
                       (run_id, state["created_at"], self._encode(state)))

    def load(self, run_id: str) -> tuple[int, dict[str, Any]]:
        valid_id(run_id)
        with self._connection() as db:
            row = db.execute("SELECT revision, state FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise WorkflowError("Run not found")
        return row[0], self._decode(row[1], run_id)

    def compare_and_swap(self, run_id: str, revision: int, state: dict[str, Any]) -> int:
        valid_id(run_id)
        if state["run_id"] != run_id:
            raise WorkflowError("Run identity cannot change")
        with self._connection() as db:
            updated = db.execute("UPDATE runs SET revision=revision+1, state=? WHERE id=? AND revision=?",
                                 (self._encode(state), run_id, revision))
            if updated.rowcount != 1:
                raise WorkflowError("Run changed concurrently; reload before retrying")
        return revision + 1

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid history limit")
        with self._connection() as db:
            rows = db.execute("SELECT id, state FROM runs ORDER BY created DESC, id DESC LIMIT ?",
                              (limit,)).fetchall()
        return [self._decode(raw, run_id) for run_id, raw in rows]

    def summaries(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return small, bounded projections without loading the whole run history."""
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid history limit")
        with self._connection() as db:
            rows = db.execute(
                """SELECT id, created,
                   json_extract(state, '$.stage'), json_extract(state, '$.calls'),
                   json_extract(state, '$.attempt'), json_extract(state, '$.paused'),
                   json_extract(state, '$.lease') IS NOT NULL
                   FROM runs ORDER BY created DESC, id DESC LIMIT ?""", (limit,)
            ).fetchall()
        keys = ("run_id", "created_at", "stage", "calls", "attempt", "paused", "interrupted")
        return [dict(zip(keys, row)) for row in rows]
