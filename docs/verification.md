# Verification matrix and release gate

Run from the repository root after install, or with PYTHONPATH=src.

```bash
python -m compileall -q src tests tools
python -m unittest discover -s tests -v
python tools/core_coverage.py
python tools/smoke.py
python -m agentnos demo
python -m agentnos run --task examples/task.json --config examples/demo-config.json
```

| Gate | Automated evidence |
|---|---|
| T01–04 strict domain, workflow, roles, immutable scope | test_engine, test_workflow, test_architecture |
| T05–06 vendor protocol | test_providers (mocked vendor transports + actual subprocess runner) |
| T07–09 revision/call budget, recovery, persistence/CAS | test_workflow, test_durable_cli |
| T10–11 snapshots, scope, verification | test_workspace, test_durable_cli |
| T12 security | test_command, test_workspace, test_providers, test_dashboard, test_durable_cli |
| T13 resource limits | test_command, test_providers, test_workflow |
| T14 approval/export | test_workflow, test_durable_cli |
| T15 CLI | test_cli, test_durable_cli |
| T16 dashboard | test_dashboard (loopback HTTP, escaping, Host, Origin, status) |
| T17 packaging | CI wheel build and clean package invocation |
| T18 legacy regression | original 23 tests |
| T19 local end-to-end | test_durable_cli, tools/smoke.py |
| T19-LIVE | manual mixed and reverse provider smoke; **not run** |

The dependency-free coverage script uses Python's standard-library tracing
and compiled executable source-line tables for domain.py, engine.py and
workflow.py. It gates aggregate line execution coverage at 90%; it is not branch
coverage, integration coverage, or proof of correctness.

CI runs the test/coverage, synthetic smoke, package build/install, and legacy
demos on Linux and Windows with Python 3.11 and 3.12. No live calls or credentials
are required. Verify CI for the exact release commit before calling it passing.

Stable release requires all automated gates and real live vendor tests, plus
review of actual sandbox/permission behavior for the target environment and
owner license decision. The current package is PEP 440 `1.0.0rc1`; GitHub tag
convention is `v1.0.0-rc.1`. A release candidate is not a production readiness claim.
