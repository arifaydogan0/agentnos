# ADR-001 — Ports and adapters with a bounded council

**Status:** Accepted for the 0.1 alpha.

## Context

The problem is workflow control, not model inference. Engineering tasks benefit from
separate planning, implementation and review; uncontrolled agent loops create costs
and unclear accountability. The first release should run without paid APIs.

## Decision

Use a small modular, hexagonal architecture in one Python process.

| Layer | Responsibility |
|---|---|
| Domain | Immutable task and strict role response schemas; terminal status definitions |
| Application | Council engine, role order, revision limits, events and historical review rounds |
| Port | AgentBackend: one structured request and one JSON-compatible response |
| Infrastructure | Offline demo and opt-in subprocess adapters |
| Presentation | CLI and local report export |

Dependencies point inward. The engine does not import concrete adapters, subprocess
management or a model vendor SDK. Each role can target a different backend.

The workflow uses a single architectural plan. Revision requests are sent back to the
implementer together with the previous implementation and reviewer findings. The
original task and plan remain fixed. A budget of N revisions allows at most N + 1
implementations. A malformed response, adapter error or unknown verdict fails closed.

Events and completed rounds provide an inspectable record of the run. They are not a
cryptographically signed audit trail or evidence verification mechanism.

## Alternatives rejected

- Multi-agent chat with no decision contract: hard to enforce terminal conditions.
- A provider-specific framework: would couple orchestration to a single vendor.
- A distributed queue or web backend in v0.1: unnecessary before the local workflow
  and adapter contract are proven.

## Consequences

Runs are synchronous and in memory until the operator exports the report. There is no
durable resume, concurrency, authorization to operate on live systems, or filesystem
sandbox. Each external command is operator-configured trusted code; its own permissions
must be controlled outside the engine.

A reviewer may be an AI model, a deterministic policy, or an operator-provided process.
An accepted verdict is not a guarantee that code is correct.
