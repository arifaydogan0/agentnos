import os
from pathlib import Path
import tempfile
import subprocess
import unittest

from agentnos.workspace import (Workspace, WorkspaceError, changes, enforce_scope, manifest,
                                safe_path)
from support import repo_at


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = repo_at(self.root / "repo")
        self.workspace = Workspace(self.root / "state")

    def test_only_pinned_git_head_not_dirty_tree(self):
        (self.repo / "answer.txt").write_text("dirty", encoding="utf-8")
        (self.repo / "secret-local.txt").write_text("not tracked", encoding="utf-8")
        commit, ref = self.workspace.source(self.repo)
        self.assertIn(len(commit), (40, 64))
        out = self.root / "checkout"
        out.mkdir()
        self.workspace.checkout(ref, out)
        self.assertEqual((out / "answer.txt").read_text(), "0")
        self.assertFalse((out / "secret-local.txt").exists())
        self.assertFalse((out / ".git").exists())
        self.assertEqual((self.repo / "answer.txt").read_text(), "dirty")

    def test_change_scope_and_git_diff(self):
        _, base = self.workspace.source(self.repo)
        copy = self.root / "copy"
        copy.mkdir()
        self.workspace.checkout(base, copy)
        (copy / "answer.txt").write_text("42", encoding="utf-8")
        candidate = self.workspace.save(copy)
        diff = changes(self.workspace.inspect(base), self.workspace.inspect(candidate))
        self.assertEqual([c["path"] for c in diff], ["answer.txt"])
        enforce_scope(diff, ("answer.txt",))
        with self.assertRaises(WorkspaceError):
            enforce_scope(diff, ("answer",))
        self.assertIn(b"42", self.workspace.diff(base, candidate))
        dest = self.root / "export"
        self.workspace.export(candidate, dest)
        self.assertEqual((dest / "answer.txt").read_text(), "42")
        with self.assertRaises(FileExistsError):
            self.workspace.export(candidate, dest)

    def test_tampered_snapshot_rejected(self):
        _, ref = self.workspace.source(self.repo)
        (self.workspace.snapshots / ref.id / "answer.txt").write_text("tampered", encoding="utf-8")
        with self.assertRaises(WorkspaceError):
            self.workspace.inspect(ref)

    def test_state_directory_inside_repo_rejected(self):
        inside = Workspace(self.repo / "private")
        with self.assertRaises(WorkspaceError):
            inside.source(self.repo)

    def test_portable_path_restrictions(self):
        for path in ("../x", "/absolute", "a/../b", "a//b", "C:/x", "a\\b", ".git/config",
                     ".env", ".env.production", ".claude/settings.json", "a/.mcp.json",
                     "CON.txt", "trailing.", "a\x00b"):
            with self.subTest(path=path), self.assertRaises(WorkspaceError):
                safe_path(path)
        self.assertEqual(safe_path("src/example.py"), "src/example.py")
        self.assertEqual(safe_path(".env.example"), ".env.example")

    def test_agent_instruction_changes_denied(self):
        with self.assertRaises(WorkspaceError):
            enforce_scope([{"path": "docs/AGENTS.md"}], ("docs",))

    def test_symlink_and_hardlink_denied(self):
        copy = self.root / "copy"
        copy.mkdir()
        (copy / "file").write_text("data", encoding="utf-8")
        try:
            os.link(copy / "file", copy / "hard")
        except OSError:
            self.skipTest("Hardlinks unavailable")
        with self.assertRaises(WorkspaceError):
            manifest(copy)
        (copy / "hard").unlink()
        try:
            (copy / "link").symlink_to(self.repo / "answer.txt")
        except OSError:
            return
        with self.assertRaises(WorkspaceError):
            manifest(copy)

    def test_source_subdirectory_still_copies_full_git_head(self):
        sub = self.repo / "nested"
        sub.mkdir()
        (sub / "child.txt").write_text("child",encoding="utf-8")
        subprocess.run(["git","add","."],cwd=self.repo,check=True,stdout=subprocess.DEVNULL)
        subprocess.run(["git","-c","user.name=Fixture","-c","user.email=fixture@example.invalid",
                        "-c","commit.gpgSign=false","commit","-qm","nested fixture"],
                       cwd=self.repo,check=True,stdout=subprocess.DEVNULL)
        commit, ref = self.workspace.source(sub)
        files = self.workspace.inspect(ref)
        self.assertEqual(set(files),{"answer.txt","untouched.txt","nested/child.txt"})
