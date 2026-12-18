"""Durable council state machine. No concrete providers, Git, SQLite or UI imports."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any, Protocol
import time
from uuid import uuid4

from .domain import AgentRequest, ContractError, Decision, Implementation, Plan, Review, Role, Task
from .ports import AgentFailure


class Stage(StrEnum):
    PLAN = "plan"
    IMPLEMENT = "implement"
    VERIFY = "verify"
    REVIEW = "review"
    AWAIT_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXHAUSTED = "exhausted"
    FAILED = "failed"


ACTIVE = frozenset({Stage.PLAN, Stage.IMPLEMENT, Stage.VERIFY, Stage.REVIEW})
ROLE_FOR_STAGE = {Stage.PLAN: Role.ARCHITECT, Stage.IMPLEMENT: Role.IMPLEMENTER,
                  Stage.REVIEW: Role.REVIEWER}


class WorkflowError(RuntimeError):
    """Invalid operation or state transition."""


@dataclass(frozen=True, slots=True)
class EffectResult:
    response: dict[str, Any]
    snapshot: dict[str, str] | None = None
    changes: tuple[dict[str, Any], ...] = ()
    metrics: dict[str, Any] | None = None


class Effects(Protocol):
    """All IO happens in the effect adapter; only the application transitions."""
    def agent(self, state: dict[str, Any], request: AgentRequest, timeout: float) -> EffectResult: ...
    def verify(self, state: dict[str, Any], timeout: float) -> dict[str, Any]: ...
    def validate_approval(self, state: dict[str, Any]) -> None: ...


class Store(Protocol):
    def create(self, state: dict[str, Any]) -> None: ...
    def load(self, run_id: str) -> tuple[int, dict[str, Any]]: ...
    def compare_and_swap(self, run_id: str, revision: int, state: dict[str, Any]) -> int: ...


def event(state: dict[str, Any], kind: str, **details: Any) -> None:
    state["events"].append({"sequence": len(state["events"]) + 1, "time": time.time(),
                            "stage": state["stage"], "attempt": state["attempt"],
                            "kind": kind, **details})


def new_state(task: Task, config: dict[str, Any], *, baseline: dict[str, str],
              commit: str, max_revisions: int, max_calls: int,
              deadline_seconds: float) -> dict[str, Any]:
    now = time.time()
    state = {
        "schema_version": 1, "run_id": str(uuid4()), "stage": Stage.PLAN.value,
        "paused": False, "lease": None, "created_at": now, "deadline": now + deadline_seconds,
        "task": asdict(task), "config": config, "source_commit": commit,
        "baseline": baseline, "candidate": baseline, "attempt": 0,
        "max_revisions": max_revisions, "max_calls": max_calls, "calls": 0,
        "plan": None, "implementation": None, "review": None, "verification": None,
        "changes": [], "events": [], "rounds": [], "error": None, "approval": None,
    }
    event(state, "created")
    return state


class Workflow:
    """Single-step CAS claims protect against competing workers and stale writes.

    A crash after claiming an effect never automatically retries it. Explicit
    recovery requires confirmation that the previous worker is stopped. The
    abandoned call still counts against the budget.
    """
    def __init__(self, store: Store, effects: Effects):
        self.store = store
        self.effects = effects

    def advance(self, run_id: str) -> dict[str, Any]:
        revision, state = self.store.load(run_id)
        stage = Stage(state["stage"])
        if stage not in ACTIVE or state["paused"] or state["lease"] is not None:
            raise WorkflowError("Run is not ready to advance")
        role = ROLE_FOR_STAGE.get(stage)
        if time.time() >= state["deadline"]:
            return self._fail(run_id, revision, state, "deadline_exceeded")
        if role is not None and state["calls"] >= state["max_calls"]:
            return self._fail(run_id, revision, state, "call_budget_exhausted")
        # Claim BEFORE performing an effect; interruption is discoverable.
        state["lease"] = str(uuid4())
        if role is not None:
            state["calls"] += 1
        event(state, "effect_started", role=role.value if role else None)
        revision = self.store.compare_and_swap(run_id, revision, state)
        start = time.monotonic()
        try:
            remaining = state["deadline"] - time.time()
            if remaining <= 0:
                return self._fail(run_id, revision, state, "deadline_exceeded")
            if stage is Stage.VERIFY:
                self._verify(state, remaining)
            else:
                assert role is not None
                self._agent(state, role, remaining)
            if time.time() >= state["deadline"]:
                return self._fail(run_id, revision, state, "deadline_exceeded")
        except ContractError:
            return self._fail(run_id, revision, state, "invalid_contract")
        except AgentFailure:
            return self._fail(run_id, revision, state, "effect_failed")
        except Exception:
            # Do not expose arbitrary provider or verification output.
            return self._fail(run_id, revision, state, "unexpected_effect_error")
        state["lease"] = None
        event(state, "effect_finished", duration_seconds=round(time.monotonic() - start, 6))
        self.store.compare_and_swap(run_id, revision, state)
        return state

    def _agent(self, state: dict[str, Any], role: Role, timeout: float) -> None:
        task = Task.from_dict(state["task"])
        plan = Plan.from_dict(state["plan"]) if state["plan"] is not None else None
        impl = Implementation.from_dict(state["implementation"]) if state["implementation"] is not None else None
        feedback = Review.from_dict(state["review"]) if state["review"] is not None else None
        request = AgentRequest(role, state["attempt"], task, plan, impl,
                               feedback if role is Role.IMPLEMENTER else None)
        effect = self.effects.agent(state, request, timeout)
        if effect.metrics:
            event(state, "provider_usage", role=role.value, metrics=effect.metrics)
        if role is Role.ARCHITECT:
            state["plan"] = asdict(Plan.from_dict(effect.response))
            state["attempt"] = 1
            state["stage"] = Stage.IMPLEMENT.value
        elif role is Role.IMPLEMENTER:
            if effect.snapshot is None:
                raise AgentFailure("No candidate snapshot")
            state["implementation"] = asdict(Implementation.from_dict(effect.response))
            state["candidate"] = effect.snapshot
            state["changes"] = list(effect.changes)
            state["review"] = None
            state["verification"] = None
            state["stage"] = Stage.VERIFY.value
        else:
            review = Review.from_dict(effect.response)
            state["review"] = asdict(review)
            if review.decision is Decision.ACCEPT:
                if not self._verified(state):
                    raise AgentFailure("Independent verification required")
                self._round(state)
                state["stage"] = Stage.AWAIT_APPROVAL.value
                event(state, "review_accepted")
            elif review.decision is Decision.REJECT:
                self._round(state)
                state["stage"] = Stage.REJECTED.value
            else:
                self._revise(state)

    def _verify(self, state: dict[str, Any], timeout: float) -> None:
        result = self.effects.verify(state, timeout)
        if (type(result.get("passed")) is not bool or
                result.get("candidate_digest") != state["candidate"]["digest"]):
            raise AgentFailure("Invalid independent verification result")
        state["verification"] = result
        if result["passed"]:
            state["stage"] = Stage.REVIEW.value
        else:
            details = tuple(f"Operator check {check['index']} exited {check['returncode']}."
                            for check in result.get("checks", []) if check["passed"] is False)
            state["review"] = asdict(Review(Decision.REVISE, (
                "Independent operator check failed; inspect the configured checks.", *details)))
            self._revise(state)

    @staticmethod
    def _verified(state: dict[str, Any]) -> bool:
        verification = state["verification"]
        return bool(verification and verification["passed"] is True and
                    verification["candidate_digest"] == state["candidate"]["digest"])

    @staticmethod
    def _round(state: dict[str, Any]) -> None:
        state["rounds"].append({
            "attempt": state["attempt"], "implementation": state["implementation"],
            "verification": state["verification"], "review": state["review"],
            "candidate": state["candidate"], "changes": state["changes"],
        })

    def _revise(self, state: dict[str, Any]) -> None:
        self._round(state)
        if state["attempt"] > state["max_revisions"]:
            state["stage"] = Stage.EXHAUSTED.value
        else:
            state["attempt"] += 1
            state["stage"] = Stage.IMPLEMENT.value

    def _fail(self, run_id: str, revision: int, state: dict[str, Any], error: str) -> dict[str, Any]:
        state.update(stage=Stage.FAILED.value, error=error, lease=None)
        event(state, "failed", error=error)
        self.store.compare_and_swap(run_id, revision, state)
        return state

    def run(self, run_id: str) -> dict[str, Any]:
        while True:
            _, state = self.store.load(run_id)
            if Stage(state["stage"]) not in ACTIVE or state["paused"] or state["lease"]:
                return state
            updated = self.advance(run_id)
            if Stage(updated["stage"]) not in ACTIVE:
                return updated

    def pause(self, run_id: str, paused: bool) -> dict[str, Any]:
        revision, state = self.store.load(run_id)
        if Stage(state["stage"]) not in ACTIVE or state["lease"]:
            raise WorkflowError("Pause/resume is allowed between effects only")
        state["paused"] = paused
        event(state, "paused" if paused else "resumed")
        self.store.compare_and_swap(run_id, revision, state)
        return state

    def recover(self, run_id: str, *, confirm_stopped: bool) -> dict[str, Any]:
        revision, state = self.store.load(run_id)
        if confirm_stopped is not True or not state["lease"] or Stage(state["stage"]) not in ACTIVE:
            raise WorkflowError("Recovery requires an interrupted effect and explicit confirmation")
        state["lease"] = None
        state["paused"] = True
        event(state, "interrupted_effect_abandoned")
        self.store.compare_and_swap(run_id, revision, state)
        return state

    def approve(self, run_id: str, *, expected_digest: str, accept: bool) -> dict[str, Any]:
        revision, state = self.store.load(run_id)
        if Stage(state["stage"]) is not Stage.AWAIT_APPROVAL or state["lease"]:
            raise WorkflowError("Run is not awaiting operator approval")
        if not expected_digest or expected_digest != state["candidate"]["digest"]:
            raise WorkflowError("Candidate digest does not match")
        if accept:
            if not self._verified(state) or state["review"]["decision"] != Decision.ACCEPT:
                raise WorkflowError("Candidate did not pass review and verification")
            self.effects.validate_approval(state)
        state["approval"] = {"decision": "approve" if accept else "reject",
                             "candidate_digest": expected_digest, "time": time.time()}
        state["stage"] = Stage.APPROVED.value if accept else Stage.REJECTED.value
        event(state, "operator_decision", decision=state["approval"]["decision"])
        self.store.compare_and_swap(run_id, revision, state)
        return state
