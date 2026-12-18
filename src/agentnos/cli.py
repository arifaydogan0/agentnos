"""Command line interface. The demo is local, free, and deterministic."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Sequence

from . import __version__
from .adapters.command import CommandBackend, CommandConfig
from .adapters.demo import DEMO_TASK, DemoBackend
from .domain import ContractError, Role, RunStatus, Task, require_fields
from .engine import Council
from .report import serialize, write_new_report


def _load_json(path: Path) -> Any:
    from .workflow_cli import load_json
    return load_json(path)


def _from_config(path: Path) -> Council:
    data = require_fields(_load_json(path), required={"roles"}, optional={"max_revisions"})
    roles = require_fields(data["roles"], required={role.value for role in Role})
    # Commands must be explicitly configured by the operator, never by agent messages.
    backends = {
        role: CommandBackend(CommandConfig.from_dict(roles[role.value]), cwd=Path.cwd())
        for role in Role
    }
    return Council(backends, max_revisions=data.get("max_revisions", 2))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentnos", description="Run a bounded agent council.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    demo = subparsers.add_parser("demo", help="Run the no-cost synthetic demonstration")
    demo.add_argument("--max-revisions", type=int, default=2)
    run = subparsers.add_parser("run", help="Run explicitly configured trusted JSON adapters")
    run.add_argument("--task", type=Path, required=True)
    run.add_argument("--config", type=Path, required=True)
    for sub in (demo, run):
        sub.add_argument("--report", type=Path, help="Save the full report to a new local file")
    from . import workflow_cli
    workflow_cli.setup(subparsers.add_parser("workflow", help="Manage persistent local council runs"))
    args = parser.parse_args(argv)
    if args.command == "workflow":
        return workflow_cli.main(args)
    try:
        # Check before agent invocation, and still use exclusive creation for races.
        if args.report is not None and args.report.exists():
            raise ValueError("Report path already exists")
        if args.command == "demo":
            task = DEMO_TASK
            council = Council({role: DemoBackend() for role in Role},
                              max_revisions=args.max_revisions)
        else:
            task = Task.from_dict(_load_json(args.task))
            council = _from_config(args.config)
        result = council.run(task)
        if args.report is not None:
            write_new_report(args.report, result)
            print(f"Report written: {args.report}", file=sys.stderr)
        print(serialize(result), end="")
        return {RunStatus.ACCEPTED: 0, RunStatus.REJECTED: 2,
                RunStatus.EXHAUSTED: 3, RunStatus.FAILED: 4}[result.status]
    except (ContractError, OSError, ValueError, RecursionError) as exc:
        # Do not print file contents or unexpected secrets from JSON inputs.
        print(f"agentnos: unable to start or export ({type(exc).__name__})", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
