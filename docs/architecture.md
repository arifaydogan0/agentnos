# Architecture decisions

## ADR-001 — Modular hexagonal council (accepted)

The product controls a workflow, not model inference. A modular single process
avoids distributed coordination, vendor SDK lock-in and runtime dependencies.
The original version-1 role contract and in-memory Council remain compatible.

| Layer | Responsibility |
|---|---|
| Domain | Immutable operator task and strict plan, implementation, review responses |
| Application | Legacy council and durable state machine; budgets, transitions, policy |
| Ports | AgentBackend, Store and Effects structural interfaces |
| Infrastructure | SQLite, snapshots, local effects and bounded CLI adapters |
| Presentation | CLI, JSON report and read-only HTTP dashboard |

The domain and application do not import concrete providers, subprocess,
SQLite, workspace or UI modules. An AST regression test enforces these edges.
The application owns decisions; provider prose cannot select commands, set a
verdict on behalf of another role, change scope or approve an export.

## ADR-002 — Durable state via SQLite optimistic concurrency (accepted)

Each run contains the fixed task, configuration, pinned source commit,
baseline/current candidate digest, budgets, completed rounds, check results and
ordered events. SQLite stores a versioned JSON checkpoint behind a monotonically
increasing compare-and-swap revision. An effect is claimed durably before calling
an adapter; a concurrent worker cannot claim the same revision. No transaction
is held open during a long provider call.

A crash after claim leaves an in-flight lease. Recovery requires explicit
confirmation that the previous worker and descendants are stopped; abandoning
a claim consumes its agent-call budget. No automatic replay. A recovered run
is paused until resumed. Each effect starts from the persisted snapshot in a
fresh copy; orphaned snapshots are not referenced by accepted states.
Snapshot integrity is rechecked before use and export. This is crash-oriented
checkpointing, not an exactly-once external API guarantee or backup system.

Schema version 0 creates schema 1; unknown database versions are rejected
rather than silently migrated. No automatic destructive migrations.

## ADR-003 — Snapshot and evidence boundary (accepted)

Copy Git's pinned HEAD blobs instead of attaching a worktree that shares the
source repository's Git directory, hooks or remote configuration. Validate
portable relative paths, regular file types, file sizes and object hashes.
Agents never receive the source checkout as their cwd. Architect and reviewer
copies must be unchanged after invocation. Implementer changes must fall inside
the operator's allowed paths. Every accepted snapshot has a SHA-256 manifest.

Checks execute operator-configured argv in fresh copies of the exact candidate
and record exit code, elapsed time and stdout digest. They are independent of
model-reported evidence, but not a proof of arbitrary code's correctness.
Only successful checks bound to the current digest can reach review acceptance.
Operator approval binds the digest again; export copies it into a new directory.

## ADR-004 — Local UI and explicit provider adapters (accepted)

A minimal read-only HTTP dashboard binds IPv4 loopback only. No remote assets,
JavaScript, mutating HTTP routes or Python web dependency. The CLI performs all
mutations. Vendor wrappers translate the existing structured role protocol
without fallback to free text, optional credentials or less restrictive modes.

Provider-based sandbox flags and copy isolation do not replace OS-level security.
External commands and verification code require explicit opt-in and a trusted
execution environment. No automatic application to a source tree, synchronization,
deployment, remote publication, real-time spend guarantees or service auth.

## Alternatives rejected

- Unbounded group chat: lacks explicit budget and terminal state.
- Provider-specific SDK dependency: couples the engine to a vendor.
- Shared Git worktrees: can expose original Git metadata and remotes.
- Distributed queue/web service: premature for a local engineering tool.
