import os
from pathlib import Path
import subprocess


def repo_at(root: Path) -> Path:
    root.mkdir()
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    def git(*args):
        subprocess.run(["git", "-c", "user.email=test@example.invalid", "-c", "user.name=Agentnos Test",
                        "-c", "core.autocrlf=false", "-c", "commit.gpgSign=false", *args],
                       cwd=root, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    git("init", "-q")
    (root / "answer.txt").write_text("0", encoding="utf-8")
    (root / "untouched.txt").write_text("original", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "fixture")
    return root
