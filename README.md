<div align="center">

# AGENTNOS

### Different roles. One accountable workflow.

A small, model-agnostic orchestration engine for teams of AI agents that **plan, implement, and independently review** work.

[![CI](https://github.com/arifaydogan0/agentnos/actions/workflows/ci.yml/badge.svg)](https://github.com/arifaydogan0/agentnos/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![Stage](https://img.shields.io/badge/stage-alpha-orange)
![Runtime dependencies](https://img.shields.io/badge/runtime%20dependencies-zero-2EA44F)

</div>

## Why Agentnos?

A powerful model can produce code, but a single agent that plans, implements and accepts its own work creates a weak review boundary. Agentnos makes the handoff explicit: separate the architectural plan, implementation evidence and reviewer decision, and limit how many revisions may occur.

The current release is a **working orchestration core**, not a hosted AI service. It includes a deterministic, offline demonstration and an opt-in adapter for trusted JSON-speaking commands. No AI API key or paid model is required to try it.

## How it works

```mermaid
flowchart TD
    Owner["Operator: objective, constraints, acceptance criteria"] --> Architect["Architect · plan"]
    Architect --> Implementer["Implementer · implementation & evidence"]
    Implementer --> Reviewer["Reviewer · decision & findings"]
    Reviewer -->|accept| Accepted["Accepted for operator review"]
    Reviewer -->|revise| Budget{"Revision budget remains?"}
    Budget -->|yes| Implementer
    Budget -->|no| Exhausted["Revision limit reached"]
    Reviewer -->|reject| Rejected["Rejected"]
    Accepted --> Report["Local run report"]
    Exhausted --> Report
    Rejected --> Report
```

- **Architect:** produces one plan within the operator's scope.
- **Implementer:** reports a proposal and its evidence; cannot grant acceptance.
- **Reviewer:** independently returns `accept`, `revise`, or `reject`.
- **Council engine:** validates each response, controls the next state and records every completed review round.
- **Operator:** decides what runs, what gets accepted into a real project, and whether anything is deployed.

## Quick start

Requirements: Python 3.11 or newer. The runtime uses only the standard library.

```bash
git clone https://github.com/arifaydogan0/agentnos.git
cd agentnos
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# On Windows PowerShell: .\.venv\Scripts\Activate.ps1

python -m pip install -e .
agentnos demo
```

The editable installation may download build tooling. For an offline run directly from the source tree:

```bash
PYTHONPATH=src python -m agentnos demo
```

On Windows PowerShell:

```powershell
$env:PYTHONPATH = "src"
python -m agentnos demo
```

The deterministic demo simulates a reviewer requesting one additional test case and accepting the second attempt. Its JSON report contains two review rounds, findings, an event sequence and a terminal status.

```text
Architect    -> validated plan
Implementer  -> attempt 1
Reviewer     -> revise: missing reference case
Implementer  -> attempt 2
Reviewer     -> accept
Council      -> accepted
```

Save the report explicitly:

```bash
agentnos demo --report demo.report.json
```

Reports contain the task and model-provided text. Keep real reports private. Existing report files are never overwritten.

## Connect your own agents

Agentnos does not require a particular model provider. Implement the `AgentBackend` port in Python, or configure trusted executables that accept the versioned request on stdin and return a single JSON object on stdout.

```bash
agentnos run --task examples/task.json --config examples/demo-config.json
```

The checked-in configuration invokes the synthetic adapter via subprocesses; it does **not** call external models. To integrate a real AI coding agent, write a small wrapper that translates the [request/response protocol](docs/protocol.md) to that agent. Choose the executable, working directory, timeout and environment variables yourself.

The built-in command adapter uses argument arrays, not a shell, and forwards only a base environment plus explicitly named variables. It is **not a sandbox**; run untrusted agents in an appropriate isolated environment. See [security boundaries](docs/security.md).

Example library usage:

```python
from agentnos import Council, Role
from agentnos.adapters.demo import DEMO_TASK, DemoBackend

council = Council({role: DemoBackend() for role in Role}, max_revisions=2)
result = council.run(DEMO_TASK)
print(result.status)
```

## Project structure

```
src/agentnos/
├── domain.py       # immutable task, plan, implementation and review contracts
├── ports.py        # agent backend interface
├── engine.py       # bounded council workflow, independent of adapters
├── adapters/      # synthetic and opt-in command integrations
├── report.py      # local JSON run report
└── cli.py          # operator interface
tests/              # contract, workflow, command and CLI regression tests
examples/           # synthetic task and runtime configuration
docs/               # architecture, protocol and security boundaries
```

- [Architecture and decisions](docs/architecture.md)
- [Adapter protocol](docs/protocol.md)
- [Security boundaries](docs/security.md)
- [Roadmap](docs/roadmap.md)

## Verification

```bash
python -m unittest discover -s tests -v
python -m agentnos demo
python -m agentnos run --task examples/task.json --config examples/demo-config.json
```

The first two completed review outcomes in the demo are deliberately different (`revise`, then `accept`). A zero-revision budget produces an exhausted run rather than acceptance.

CLI exit codes: `0` accepted, `2` rejected, `3` exhausted, `4` failed. A reviewer decision is not a verified deployment authorization.

## Status

Early alpha (0.1.0). The focus is a small, testable, local orchestration core. Real provider wrappers, workspace isolation and stronger evidence verification are future work. No production readiness or security certification is claimed.
