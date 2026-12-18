# Roadmap

## 0.1 — council core (complete)
- Role contracts, in-memory bounded revisions, JSON reports, offline demo, custom adapter.

## 1.0.0-rc.1 — durable local product
- Persisted staged workflow and operator approval.
- Git HEAD snapshots, scoped candidate changes, independent checks, digest-bound export.
- Codex/Claude CLI wrappers and usage capture (offline fixture-tested).
- SQLite run checkpoints and read-only loopback dashboard.
- Local deterministic smoke, cross-platform CI, package and security/usage docs.

## Stable 1.0.0 release gate
- Authenticated mixed and reverse live smoke with actual current CLI versions.
- Verify documented flags and permission behavior on intended platforms.
- Resolve any live integration findings and rerun all offline tests/CI.
- Owner license decision. Public source visibility is not an open-source license.

Future work, not promised: externally enforced OS isolation, policy plugins,
remote multi-user service, scheduling, signed evidence/retention, dependency-aware
verification and additional model providers.
