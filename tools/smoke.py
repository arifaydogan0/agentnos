"""Create a synthetic repository and exercise the durable workflow.

Default: deterministic local Python adapters, no model or network. A live provider
test requires --live and --allow-live; it may consume the operator's subscription
or API quota. Never executes against a user project.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from agentnos.cli import main as cli
from agentnos.workspace import private_dir

FAKE = """
import json,sys
from pathlib import Path
r=json.load(sys.stdin)
if r['role']=='architect':
    print(json.dumps({'steps':['Set answer.txt to 42'],'risks':[]}))
elif r['role']=='implementer':
    Path('answer.txt').write_text('41' if r['attempt']==1 else '42',encoding='utf-8')
    print(json.dumps({'summary':'Changed answer','evidence':['unverified claim']}))
else:
    print(json.dumps({'decision':'accept','findings':[]}))
"""
CHECK = "from pathlib import Path; assert Path('answer.txt').read_text(encoding='utf-8').strip() == '42'"


def fixture(root: Path) -> Path:
    repo = root / "source"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    def git(*args):
        subprocess.run(["git", "-c", "user.name=Agentnos Smoke", "-c", "user.email=smoke@example.invalid",
                        "-c", "core.autocrlf=false", "-c", "commit.gpgSign=false", *args],
                       cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    git("init","-q")
    (repo / "answer.txt").write_text("0", encoding="utf-8")
    git("add",".")
    git("commit","-qm","synthetic fixture")
    return repo


def smoke(root: Path, args: argparse.Namespace) -> int:
    repo = fixture(root)
    task = root / "task.json"
    task.write_text(json.dumps({"objective":"Set answer.txt to the number 42.",
        "constraints":["Only change answer.txt; no other files, network tools, commits or deployment."],
        "acceptance_criteria":["answer.txt contains exactly 42, ignoring surrounding whitespace."]}), encoding="utf-8")
    if args.live:
        codex = {"provider":"codex", "executable":args.codex,
                 "env_allowlist":args.env, "timeout_seconds":240}
        claude = {"provider":"claude", "executable":args.claude,
                  "env_allowlist":args.env, "timeout_seconds":240, "max_turns":8}
        if args.codex_model:
            codex["model"] = args.codex_model
        if args.claude_model:
            claude["model"] = args.claude_model
        first, second = (codex, claude) if args.live == "mixed" else (claude, codex)
        roles = {"architect":first, "implementer":second, "reviewer":first}
    else:
        roles = {role:{"provider":"command", "argv":[sys.executable,"-c",FAKE]}
                 for role in ("architect","implementer","reviewer")}
    config = root / "config.json"
    config.write_text(json.dumps({"roles":roles,"allowed_paths":["answer.txt"],
        "checks":[{"argv":[sys.executable,"-c",CHECK]}], "max_revisions":1,
        "max_calls":5,"deadline_seconds":900}, indent=2), encoding="utf-8")
    state = root / "state"
    def call(*command):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli(["workflow","--state",str(state),*map(str,command)])
        return code, json.loads(buffer.getvalue()) if buffer.getvalue() else {}
    code, started = call("start","--repo",repo,"--task",task,"--config",config)
    if code:
        return code
    run_id = started["run_id"]
    code, result = call("run",run_id,"--allow-external")
    if code or result.get("stage") != "awaiting_approval":
        print(json.dumps({"run_id":run_id,"stage":result.get("stage"),"error":result.get("error")}))
        return code or 4
    # Do not auto-approve a real model run. In synthetic mode an intentional
    # fixture-only approval exercises the entire export contract.
    if not args.live:
        code, result = call("approve",run_id,"--digest",result["candidate"]["digest"])
        if code:
            return code
        code, _ = call("export",run_id,"--destination",root/"exported")
        if code or (root/"exported"/"answer.txt").read_text() != "42":
            return code or 4
    if (repo/"answer.txt").read_text() != "0":
        return 4
    print(json.dumps({"run_id":run_id,"stage":result["stage"],"attempt":result["attempt"],
        "calls":result["calls"],"candidate_digest":result["candidate"]["digest"],
        "state":str(state),"live":bool(args.live)}, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory",type=Path,help="New directory to retain private smoke evidence")
    parser.add_argument("--live", choices=["mixed","reverse"], help="Opt into real vendor CLIs")
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--codex",default="codex")
    parser.add_argument("--claude",default="claude")
    parser.add_argument("--codex-model")
    parser.add_argument("--claude-model")
    parser.add_argument("--env",action="append",default=[],help="Explicit environment variable name (not value)")
    args=parser.parse_args()
    if args.live and (not args.allow_live or args.directory is None):
        parser.error("Live tests require --allow-live and a new private --directory")
    if args.directory:
        args.directory.mkdir(mode=0o700, exist_ok=False)
        return smoke(private_dir(args.directory),args)
    with tempfile.TemporaryDirectory(prefix="agentnos-smoke-") as directory:
        return smoke(Path(directory),args)


if __name__ == "__main__":
    raise SystemExit(main())
