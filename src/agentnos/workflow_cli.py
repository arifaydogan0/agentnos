"""Presentation for durable runs, leaving the original v1 protocol CLI intact."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any

from .adapters.process import strict_json
from .config import Settings
from .domain import ContractError, Task
from .local import LocalEffects
from .ports import AgentFailure
from .storage import SqliteStore
from .workflow import Stage, Workflow, WorkflowError, new_state
from .workspace import Snapshot, Workspace, WorkspaceError

MAX_CONFIG_BYTES = 1_000_000


def load_json(path: Path) -> Any:
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        raise ValueError("JSON input too large")
    return strict_json(raw.decode("utf-8"))


def setup(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state", required=True, type=Path, help="Private state directory (outside source)")
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("start", help="Snapshot Git HEAD and persist a new workflow")
    start.add_argument("--repo", required=True, type=Path)
    start.add_argument("--task", required=True, type=Path)
    start.add_argument("--config", required=True, type=Path)
    for action in ("step", "run", "resume", "pause", "recover", "show", "diff", "approve", "reject", "export"):
        command = sub.add_parser(action)
        command.add_argument("run_id")
        if action in {"step", "run"}:
            command.add_argument("--allow-external", action="store_true",
                                 help="Authorize configured external agents and candidate checks")
        elif action in {"approve", "reject"}:
            command.add_argument("--digest", required=True, help="Exact candidate SHA-256")
        elif action == "recover":
            command.add_argument("--confirm-stopped", action="store_true")
        elif action == "export":
            command.add_argument("--destination", required=True, type=Path)
    sub.add_parser("list")
    dashboard = sub.add_parser("dashboard")
    dashboard.add_argument("--port", type=int, default=8765)


def emit(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False))


def _code(state: dict[str, Any]) -> int:
    if state.get("paused") or state.get("lease"):
        return 5
    return {Stage.REJECTED: 2, Stage.EXHAUSTED: 3, Stage.FAILED: 4}.get(Stage(state["stage"]), 0)


def main(args: argparse.Namespace) -> int:
    try:
        if args.action == "start":
            # Validate all operator inputs BEFORE creating any persistent state.
            task = Task.from_dict(load_json(args.task))
            config = load_json(args.config)
            settings = Settings.from_dict(config)
            # Avoid creating even the state directory inside the source repository.
            from .workspace import git_output
            root = Path(os.fsdecode(git_output(args.repo.resolve(), "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
            if args.state.resolve().is_relative_to(root):
                raise WorkspaceError("State directory must be outside source")
            workspace = Workspace(args.state)
            store = SqliteStore(workspace.root)
            commit, baseline = workspace.source(args.repo)
            state = new_state(task, config, baseline=baseline.to_dict(), commit=commit,
                              max_revisions=settings.max_revisions, max_calls=settings.max_calls,
                              deadline_seconds=settings.deadline_seconds)
            store.create(state)
            emit(state)
            return 0

        workspace = Workspace(args.state)
        store = SqliteStore(workspace.root)
        effects = LocalEffects(workspace, allow_external=getattr(args, "allow_external", False))
        workflow = Workflow(store, effects)
        if args.action == "list":
            emit(store.summaries())
            return 0
        if args.action == "dashboard":
            from .dashboard import make_server
            with make_server(store, args.port) as server:
                print(f"Agentnos dashboard: http://127.0.0.1:{server.server_port}", file=sys.stderr, flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
            return 0

        _, state = store.load(args.run_id)
        if args.action in {"run", "step"}:
            # Refuse opt-in errors before acquiring a claim or consuming a call.
            effects.settings(state)
            state = workflow.run(args.run_id) if args.action == "run" else workflow.advance(args.run_id)
        elif args.action in {"pause", "resume"}:
            state = workflow.pause(args.run_id, args.action == "pause")
        elif args.action == "recover":
            state = workflow.recover(args.run_id, confirm_stopped=args.confirm_stopped)
        elif args.action in {"approve", "reject"}:
            state = workflow.approve(args.run_id, expected_digest=args.digest, accept=args.action == "approve")
        elif args.action == "diff":
            print(workspace.diff(Snapshot.from_dict(state["baseline"]),
                                 Snapshot.from_dict(state["candidate"])).decode("utf-8", errors="replace"), end="")
            return 0
        elif args.action == "export":
            effects.export_approved(state, args.destination)
            emit({"exported": str(args.destination), "candidate_digest": state["candidate"]["digest"]})
            return 0
        emit(state)
        return 0 if args.action in {"pause", "resume", "recover", "show"} else _code(state)
    except KeyboardInterrupt:
        print("agentnos: interrupted; inspect run state before recovery", file=sys.stderr)
        return 130
    except (WorkflowError, WorkspaceError, ContractError) as exc:
        print(f"agentnos: {exc}", file=sys.stderr)
        return 4
    except (OSError, ValueError, TypeError, sqlite3.Error, AgentFailure, RecursionError) as exc:
        print(f"agentnos: operation failed ({type(exc).__name__})", file=sys.stderr)
        return 4
