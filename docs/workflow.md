# Durable workflow guide

## Configuration

Task contract remains the same as [v1 role protocol](protocol.md):
`objective`, `constraints` and nonempty `acceptance_criteria`. Scope is immutable
from the application's perspective. Do not store credentials in tasks or configs.

| Field | Meaning |
|---|---|
| roles | Exactly architect, implementer, reviewer; each selects a provider |
| allowed_paths | Nonempty exact relative paths or directory prefixes; no glob expansion or "." |
| checks | Up to 16 operator-selected JSON argv commands, each run in its own candidate copy |
| max_revisions | 0–10 (default 2); the initial attempt is not a revision |
| max_calls | 1–23; default 1 + 2 × (max_revisions + 1) |
| deadline_seconds | Positive, at most 86400; default 1800, includes pause time |

For real roles, at least one independent check is mandatory. Do not mix mock
roles with external roles. All-mock without checks is explicitly labeled
`synthetic_snapshot_only`, never evidence of real implementation correctness.
The legacy `agentnos run` command continues to support the old config and does
not use durable checkpoints or the operator-approval workflow.

Provider `command` accepts `argv`, `timeout_seconds` and `env_allowlist` in addition
to its provider selector. It consumes the original JSON v1 protocol via stdin.
Use native executable files; on Windows .cmd/.bat/.ps1 launchers are refused.
Use an absolute executable path when PATH discovery is ambiguous.

Provider `codex` or `claude` accepts optional `executable`, `model`, `effort`,
`timeout_seconds` (default 300) and `env_allowlist`. Claude additionally supports
`max_turns` (default 12, range 1–100) and estimated per-call `max_budget_usd`.
The adapter validates known effort names; the provider validates model capability.
Explicitly select model IDs supported by your installed CLI and account.

- Codex uses noninteractive `exec`, JSONL completion, a generated role schema,
  ephemeral sessions, ignores user configuration, read-only sandbox for architect
  and reviewer, and workspace-write for implementer with network disabled.
  No elevated sandbox fallback. See
  [Codex noninteractive mode](https://developers.openai.com/codex/noninteractive).
- Claude uses print mode, a JSON schema and the structured output envelope, restricted
  mode, explicit tool lists, no session persistence, and an empty strict MCP config.
  No shell tool in built-in Claude roles. Managed provider configuration may still
  apply. See [Claude CLI reference](https://code.claude.com/docs/en/cli-reference).
- These flags require sufficiently recent CLI versions; actual live compatibility
  is not yet validated. Unsupported flags or unauthenticated sessions fail.
  Set only necessary environment names; provider credential paths and account
  access are the operator's responsibility. Never embed secrets in argv/config.

## Workflow commands

All use `agentnos workflow --state PRIVATE_DIRECTORY COMMAND`. The state directory
must be outside the source repo; on POSIX it must be owned by the current user
and mode 0700. On Windows use an account-private directory and suitable ACLs.

| Command | Behavior |
|---|---|
| start --repo PATH --task FILE --config FILE | Validate scope and snapshot tracked blobs from Git HEAD |
| step RUN --allow-external | Advance exactly one effect; flag needed for real agents/checks |
| run RUN --allow-external | Advance until pause, interruption, approval or terminal failure |
| pause / resume RUN | Change the paused flag between effects |
| recover RUN --confirm-stopped | Abandon a claimed effect only after verifying old worker stopped; pause |
| show RUN | Private JSON checkpoint |
| list | Up to 100 recent compact run summaries |
| diff RUN | Inspect Git no-index binary-capable diff; not an apply command |
| approve / reject RUN --digest SHA256 | Explicit decision for current candidate digest |
| export RUN --destination NEW_DIR | Copy only the approved, revalidated candidate |
| dashboard --port 8765 | Local read-only browser view |

Press Ctrl+C to interrupt current work; inspect state, stop all external workers
before explicit recovery, then resume. Pausing is not a remote kill operation.
In-flight recovery may cause a duplicate paid provider call if retried; abandoned
agent calls stay in the budget. Deadline includes pauses and is checked before and
after effects; subprocess call time is limited, but local snapshot and cleanup
work is not a hard OS-enforced deadline. Approval after the external work deadline
is permitted because it does not invoke a provider.

Status codes for advancing: 0 successful transition (possibly awaiting approval,
**not** approval), 2 rejected, 3 exhausted, 4 failure, 5 paused/in-flight,
130 Ctrl+C. Queries and successful pause/resume/recover commands return 0.
`show` includes sensitive content: keep reports private. Errors are sanitized;
CLI-specific diagnosis may require running your approved provider's own local
diagnostics outside Agentnos.

## Independent evidence and metrics

An attempt records file hashes, changes, check exit codes, output SHA-256 and
elapsed seconds; output text and stderr are not stored. A successful test exit
is distinct from an agent's evidence claim. Use checks/fixtures outside the
allowed edit scope, or trusted commands that validate behavior independently.
Every check starts from a fresh candidate, so avoid relying on artifacts from
a preceding check. A reviewer never runs when verification fails.

Vendor-reported usage (tokens and Claude estimated cost, if supplied) is captured
separately from measured effect duration. Missing data is unknown, not zero.
No global dollar cap or accurate billing guarantee. Calls, revisions and elapsed
time are the enforced application budgets; CLI-level turns/cost are best effort.

## Live smoke gates (manual; may consume quota)

Use a new private directory and already configured/authenticated native CLIs.
These commands operate on a synthetic repository only. They require explicit
approval and may call both providers; default CI never runs them.

```bash
python tools/smoke.py --live mixed --allow-live --directory /tmp/agentnos-live-a
python tools/smoke.py --live reverse --allow-live --directory /tmp/agentnos-live-b
```

Set `--codex` / `--claude` executable paths, model overrides or repeated
`--env VARIABLE_NAME` flags as needed; never pass secret values on the command
line. Supply a suitable Windows path on Windows. The test must reach
`awaiting_approval` with both providers exercised and the source unchanged.
It will not auto-approve a real model-generated candidate.
