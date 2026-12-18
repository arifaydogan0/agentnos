# Security boundaries

Agentnos is local orchestration software, **not a security sandbox, a service
authorization system, or a production deployment tool**. Use trusted repos and
processes. Use a dedicated least-privilege OS user or externally sandboxed
environment for real AI agents and candidate verification. Never grant access
to production credentials, hosts or network resources merely to run a council.

## Enforced application controls

- Fixed operator task and configuration, explicit roles, bounded revisions/calls,
  versioned strict JSON validation, no model-generated command execution.
- An external workflow requires explicitly configured checks; independent check
  failure cannot reach reviewer acceptance. Mock roles cannot impersonate real
  roles in a mixed workflow.
- Durable claim and optimistic CAS protect concurrent state transitions.
- Source is pinned tracked Git HEAD, not the dirty/untracked working tree.
  No linked worktree, source Git metadata, remotes, hooks, symlinks or submodules
  are copied. Portable relative paths are validated; case collisions, special
  files, hard links, known provider settings paths and common .env secret names
  are rejected. Other credential filenames are not automatically detected.
- Every effect gets a fresh candidate copy. Architect/reviewer changes to
  that copy fail. Implementer changes are compared against the baseline and
  restricted to allowed paths; agent instruction files cannot be modified.
  Manifest hashes cover file paths, contents, size and executable flag on POSIX.
- The current snapshot and verified digest are checked again for approval/export.
  Export only into a new location; never auto-apply, auto-commit, push or deploy.
- Native subprocess argv, no shell, limited inherited environment, output-size
  and timeout bounds; POSIX process groups are terminated on exit/timeout.
- Codex/Claude flags reduce capabilities when supported; adapter failures close
  the workflow without fallback to looser flags.
- SQLite state directory is owner-only on POSIX, DB is 0600. No HTTP mutation routes,
  dashboard binds 127.0.0.1; exact Host validation, Origin rejection, no cross-origin
  access, escaped HTML, CSP, no remote assets and no-store responses.

## Not guaranteed

- Copy isolation and provider flags do not constrain arbitrary trusted subprocesses
  to the copy. They may touch other paths, network or credentials accessible to the
  OS account. Candidate tests execute code and must be explicitly authorized.
  A malicious process can race filesystem checks, escape process groups, spawn
  detached children, or consume disk/memory before inspection. Windows process
  termination guarantees direct child only; use external process containment.
- Application deadlines are not kernel-wide resource quotas. No hard aggregate
  dollar cap; vendor cost estimates and rate limits can differ from billing.
- Git blobs are copied without checkout filters; repositories containing forbidden
  paths, links, submodules, very large files or trees are unsupported. Snapshot
  bounds: 3,000 files, 8 MiB/file, 64 MiB total, portable path length 512.
  Empty directories are not tracked; executable metadata is platform-dependent.
- Model claims, green tests and independent role contracts do not establish
  semantic correctness. Checks can be insufficient, self-fulfilling or malicious.
  Keep the verification logic outside agent edit scope whenever possible.
- Local state contains private task/configuration, agent responses and evidence.
  It is not encrypted, cryptographically signed, redacted or tamper-proof.
  Do not publish private state or report contents. Windows ACLs are the operator's
  responsibility; other local users/processes may access the loopback dashboard.
  Loopback is not multi-user auth, and dashboard must not be proxied to the internet.
- Recovery requires explicit confirmation the old process and descendants stopped.
  No automatic recovery of external side effects, orphan cleanup, retention policy,
  transactional filesystem/DB backup or multi-host concurrency.
- The legacy v0.1 `run` CLI remains a trusted-command simulation interface without
  durable snapshots, external opt-in prompt or approval. Prefer `workflow` for real tasks.

## Usage policy

Store private state outside source and synced/public folders, inspect all allowed
paths/checks, explicitly authorize external calls, review changes and evidence
before selecting the matching digest, and follow your regular repository review.
Treat user-supplied task and repository contents as sensitive and never embed
secret values in task, JSON argv or reports. Real provider integration sends data
to those services and may consume subscription or API quota.
