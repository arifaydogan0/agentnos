<div align="center">

# AGENTNOS

### Different roles. One accountable workflow.

Model-agnostic, local-first orchestration for engineering agents that **plan, implement, verify, and review**.

[![CI](https://github.com/arifaydogan0/agentnos/actions/workflows/ci.yml/badge.svg)](https://github.com/arifaydogan0/agentnos/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![Stage](https://img.shields.io/badge/stage-release%20candidate-orange)
![Runtime dependencies](https://img.shields.io/badge/runtime%20dependencies-zero-2EA44F)

</div>

## Why Agentnos?

One model planning, editing and accepting its own work creates a weak review boundary.
Agentnos makes the handoff explicit, preserving the operator's original task,
bounding revisions and calls, recording independent checks, and requiring an
operator decision before exporting the candidate. It never applies changes to
the source repository, commits, pushes or deploys on your behalf.

```mermaid
flowchart TD
    Owner["Operator: task, scope, checks and budgets"] --> Snapshot["Snapshot pinned Git HEAD"]
    Snapshot --> Architect["Architect · plan"]
    Architect --> Implementer["Implementer · candidate"]
    Implementer --> Verify{"Operator-configured checks"}
    Verify -->|pass| Reviewer["Reviewer · decision"]
    Verify -->|fail| Budget{"Revision available?"}
    Reviewer -->|revise| Budget
    Budget -->|yes| Implementer
    Budget -->|no| Exhausted["Exhausted"]
    Reviewer -->|reject| Rejected["Rejected"]
    Reviewer -->|accept| Human{"Operator approves exact digest?"}
    Human -->|approve| Export["Approved snapshot export"]
    Human -->|reject| Rejected
```

## Status: 1.0.0 release candidate

The durable engine, workspace snapshots, subprocess adapters, evidence checks,
approval, SQLite history and loopback dashboard are implemented and exercised by
offline tests. Built-in Codex and Claude Code adapters implement documented
structured-output CLI contracts, **but live authenticated vendor calls have not
yet been verified**. The stable v1.0.0 gate is intentionally open.

Agentnos is a **local orchestration tool for trusted projects and configured
processes, not an OS security sandbox**. Read [security boundaries](docs/security.md)
before connecting real agents. The repository is public; no license has been
selected yet. Public visibility alone does not grant a license to redistribute it.

## Quick start

Requirements: Python 3.11+ and Git for durable workflows. No runtime Python
dependencies, model account, or API key is needed for the offline examples.

```bash
git clone https://github.com/arifaydogan0/agentnos.git
cd agentnos
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e .

agentnos --version
agentnos demo
python tools/smoke.py
```

The classic demo is an in-memory council simulation. The durable smoke test
creates a temporary synthetic Git repository, uses local deterministic Python
subprocesses, deliberately fails an independent test on attempt one, passes on
attempt two, records reviewer and operator acceptance, and exports the approved
snapshot. The original repository is checked for changes. No network calls occur.

To retain the synthetic run and see the dashboard, choose a **new** directory
outside your project (replace the path on Windows as appropriate):

```bash
python tools/smoke.py --directory /tmp/agentnos-demo
agentnos workflow --state /tmp/agentnos-demo/state dashboard
```

Open http://127.0.0.1:8765 in a browser on the same machine. The panel is read-only
and displays real local workflow stages, candidate digest, evidence checks,
provider usage when available, and event history.

## Work with your own repository

Commit the source changes you want to include first; dirty and untracked files
are deliberately excluded. Choose explicit allowed file paths and an independent
verification command. Review [example mixed configuration](examples/mixed-config.json)
and adapt it to your repository; the sample test command assumes Python unit tests.

```bash
agentnos workflow --state /path/to/private-state start \
  --repo /path/to/project --task task.json --config config.json
```

Copy the returned run ID. The following commands operate on persisted state:

```bash
agentnos workflow --state /path/to/private-state run RUN-ID --allow-external
agentnos workflow --state /path/to/private-state show RUN-ID
agentnos workflow --state /path/to/private-state diff RUN-ID
```

The explicit `--allow-external` flag authorizes the configured external processes
and checks each time work is advanced. Vendor calls may use your subscription
or API quota and send task/repository data to a provider. Agentnos does not
authenticate on your behalf. Use a trusted isolated account/machine, approved
data, native CLI binaries, and the provider's supported credentials.

When the candidate is awaiting approval, inspect its diff and evidence first.
Copy the exact candidate SHA-256 digest from the report:

```bash
agentnos workflow --state /path/to/private-state approve RUN-ID --digest SHA256
agentnos workflow --state /path/to/private-state export RUN-ID --destination /path/to/new-folder
```

Export writes a **new directory**, not a merge or patch to the original project.
The Git no-index diff is for review, not automatic application. A manual
operator decision and your normal Git review process remain necessary.

Other commands: `step`, `pause`, `resume`, `recover --confirm-stopped`, `reject --digest`,
`list`, `dashboard --port 8765`. See [workflow guide](docs/workflow.md).

## Providers

| Provider | Role protocol | Status |
|---|---|---|
| Mock | Deterministic offline simulation | Tested |
| Custom command | JSON stdin/stdout, version 1 | Actual local subprocess E2E tested |
| Codex CLI | JSONL turn completion and JSON Schema result | Fixture-tested; live verification pending |
| Claude Code CLI | Print mode and structured output envelope | Fixture-tested; live verification pending |

Set `model`, `effort`, `executable`, `timeout_seconds` and explicit
`env_allowlist` per role. Claude supports an optional estimated per-call
`max_budget_usd` and `max_turns`. Model-specific effort compatibility depends on
the installed provider and model. Invalid or unsupported calls fail closed;
Agentnos never retries with a different model or relaxed permissions.

## Architecture

```text
src/agentnos/
├── domain.py / ports.py   # strict versioned role contracts
├── engine.py              # backward-compatible in-memory council
├── workflow.py            # durable workflow, application ports and transitions
├── config.py              # operator-controlled configuration
├── local.py               # local effect adapter
├── workspace.py          # pinned Git snapshots, scope and hashes
├── storage.py            # SQLite CAS checkpoints
├── adapters/             # bounded subprocess runner, custom and vendor CLI adapters
├── workflow_cli.py       # durable command interface
├── dashboard.py          # read-only loopback HTTP presentation
└── cli.py                # entry point and legacy commands
```

- [Architecture and ADRs](docs/architecture.md)
- [Workflow and configuration](docs/workflow.md)
- [Versioned adapter protocol](docs/protocol.md)
- [Security boundaries](docs/security.md)
- [Verification and release gates](docs/verification.md)
- [Roadmap](docs/roadmap.md)

## Development

```bash
python -m unittest discover -s tests -v
python tools/core_coverage.py
python tools/smoke.py
python -m agentnos run --task examples/task.json --config examples/demo-config.json
```

When running directly from source without installation, set `PYTHONPATH=src`
(`$env:PYTHONPATH = "src"` in PowerShell). CI covers Linux and Windows with
Python 3.11 and 3.12, runs a dependency-free core line-coverage gate,
the offline smoke workflow, and builds and installs the wheel.
