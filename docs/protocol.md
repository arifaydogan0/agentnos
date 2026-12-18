# Agent adapter protocol — v1

The adapter receives one UTF-8 JSON object on stdin and must emit exactly one UTF-8
JSON object on stdout. It should exit 0 for a response; nonzero exits, malformed
JSON, timeouts, unknown/missing fields or invalid response contracts fail the run.
Send logs to stderr. The current subprocess adapter does not retain stderr.

The request includes:

```json
{
  "protocol_version": 1,
  "role": "implementer",
  "attempt": 2,
  "task": {
    "objective": "Design a temperature conversion example",
    "constraints": ["Do not deploy"],
    "acceptance_criteria": ["Include reference cases"]
  },
  "plan": {"steps": ["Define formula"], "risks": []},
  "implementation": {"summary": "Previous proposal", "evidence": ["0 C -> 32 F"]},
  "previous_review": {"decision": "revise", "findings": ["Add a missing case"]}
}
```

The architecture request has attempt 0. Implementation and review attempts begin
at 1. Fields that do not apply to the role are null. For a reviewer, the
implementation is the current attempt rather than the previous one.

## Output by role

Architect:
```json
{"steps": ["Define formula", "Check reference cases"], "risks": ["Rounding"]}
```

Implementer:
```json
{"summary": "Proposed formula", "evidence": ["Example test output"]}
```

Reviewer:
```json
{"decision": "revise", "findings": ["Include 100 Celsius"]}
```

Valid decisions: accept, revise, reject. Revise and reject require at least one
finding. Lists contain at most 64 non-blank text entries, with each text value
at most 16,000 characters. Extra output fields are invalid. The architect must
provide at least one step.

A wrapper should translate these objects into the particular model's request and
structured output format. It must keep the operator's constraints visible, must
not claim unverified evidence, and must not expand its permissions or scope based
on agent-generated text.

## Command configuration

```json
{
  "max_revisions": 2,
  "roles": {
    "architect": {"argv": ["python", "-m", "agentnos.demo_adapter"]},
    "implementer": {"argv": ["python", "-m", "agentnos.demo_adapter"]},
    "reviewer": {"argv": ["python", "-m", "agentnos.demo_adapter"]}
  }
}
```

Each role accepts an argument array, optional timeout_seconds (positive to 3600,
default 120) and optional env_allowlist naming environment variables to inherit.
Secret values do not belong in configuration. Run from a trusted working directory.
The engine supports zero to ten revisions. There is no autonomous command selection.

## Durable orchestration in 1.0 RC

The agent request/response contract above remains unchanged. The durable
workflow stores its own versioned state separately: operator task/config,
baseline and candidate digests, attempt, lease, events, rounds, independent
verification, and explicit operator approval. Agent output cannot supply
workflow state, snapshots, commands or permission changes. Native CLI wrappers
use a role JSON Schema and validate the resulting object again via the domain
contract. Built-in vendor reviewers also receive the separately recorded
operator verification summary as context. Custom command adapters continue to
receive exactly the v1 request; verification still gates their review.

See [workflow guide](workflow.md) for the distinct durable configuration format.
