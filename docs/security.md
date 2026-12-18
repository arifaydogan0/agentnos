# Security boundaries

Agentnos is a local alpha orchestration engine, **not** an enforcement sandbox.

## What is enforced
- Only operator-configured role backends are invoked.
- Strict role-specific response schemas; invalid decisions and responses fail closed.
- A bounded revision count; no automatic deploy or commit operation in the engine.
- Command adapters use an argv array with shell=False and a per-call timeout.
- The adapter inherits a small base process environment plus explicitly allowed
  variables. Raw stderr and adapter error messages are not embedded in the run report.
- Reports are created exclusively, without overwriting existing files; POSIX files
  are requested with owner-only permissions.

## What is not enforced
- Task constraints are instructions to agents, not filesystem, network, or OS policies.
- A trusted configured process can read or modify files, spawn processes, contact
  networks or use credentials it can access. Its timeout does not guarantee that
  all descendants terminate. The size limit is a response validation limit,
  not a memory/disk/process resource quota.
- The reviewer can be wrong or can be backed by the same model. Role separation
  is a structural contract, not proof of independent factual validation.
- Reports include operator task content, summaries, evidence and reviewer findings.
  They are neither redacted nor tamper-proof. Do not publish real reports.
- No production access control, persistence, retry scheduling, or live system
  integration is supplied.

For real provider wrappers, use a dedicated least-privilege workspace, allow only
necessary secrets and network access, and enforce independent human approval for
irreversible actions. The default demo is offline and synthetic.
