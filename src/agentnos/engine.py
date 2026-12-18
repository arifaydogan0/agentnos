"""The council use case: plan once, implement, review, and revise within a budget."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from uuid import uuid4

from .domain import (
    MAX_REVISIONS, AgentRequest, ContractError, Decision, Implementation,
    Plan, Review, Role, RunStatus, Task,
)
from .ports import AgentBackend, AgentFailure


@dataclass(frozen=True, slots=True)
class Event:
    sequence: int
    timestamp: str
    role: Role
    attempt: int
    kind: str
    detail: str


@dataclass(frozen=True, slots=True)
class ReviewRound:
    attempt: int
    implementation: Implementation
    review: Review


@dataclass(frozen=True, slots=True)
class CouncilResult:
    run_id: str
    status: RunStatus
    task: Task
    plan: Plan | None
    implementation: Implementation | None
    review: Review | None
    events: tuple[Event, ...]
    rounds: tuple[ReviewRound, ...]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serializable run record. It may contain private task and agent output."""
        return {"schema_version": 1, **asdict(self)}


class Council:
    """A synchronous, bounded workflow with separate role adapters.

    A successful review is a workflow decision, not authorization to deploy.
    The engine cannot enforce the capabilities or sandbox of external agents.
    """

    def __init__(
        self,
        backends: Mapping[Role, AgentBackend],
        *,
        max_revisions: int = 2,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if set(backends) != set(Role):
            raise ValueError("Exactly one backend for each council role is required")
        if type(max_revisions) is not int or not 0 <= max_revisions <= MAX_REVISIONS:
            raise ValueError(f"max_revisions must be between 0 and {MAX_REVISIONS}")
        self._backends = dict(backends)
        self._max_revisions = max_revisions
        self._clock = clock

    def run(self, task: Task) -> CouncilResult:
        """Execute one independent run. Only the reviewer can decide acceptance."""
        events: list[Event] = []
        rounds: list[ReviewRound] = []
        run_id = str(uuid4())
        plan: Plan | None = None
        implementation: Implementation | None = None
        review: Review | None = None
        role = Role.ARCHITECT
        attempt = 0

        def record(kind: str, detail: str) -> None:
            events.append(Event(len(events) + 1, self._clock().isoformat(),
                                role, attempt, kind, detail))

        def finish(status: RunStatus, error: str | None = None) -> CouncilResult:
            record("run_finished", status.value)
            return CouncilResult(run_id, status, task, plan, implementation,
                                 review, tuple(events), tuple(rounds), error)

        def invoke(request: AgentRequest) -> dict[str, Any]:
            record("requested", "Role handoff")
            return self._backends[request.role].invoke(request)

        try:
            plan = Plan.from_dict(invoke(AgentRequest(role, attempt, task)))
            record("plan_received", "Validated architectural plan")

            for attempt in range(1, self._max_revisions + 2):
                role = Role.IMPLEMENTER
                previous = implementation
                feedback = review
                # No stale accepted/rejected data is carried as a current outcome.
                implementation = None
                review = None
                implementation = Implementation.from_dict(invoke(
                    AgentRequest(role, attempt, task, plan, previous, feedback)))
                record("implementation_received", "Validated implementation report")

                role = Role.REVIEWER
                review = Review.from_dict(invoke(
                    AgentRequest(role, attempt, task, plan, implementation)))
                rounds.append(ReviewRound(attempt, implementation, review))
                record("review_received", review.decision.value)
                if review.decision is Decision.ACCEPT:
                    return finish(RunStatus.ACCEPTED)
                if review.decision is Decision.REJECT:
                    return finish(RunStatus.REJECTED)
                if attempt > self._max_revisions:
                    return finish(RunStatus.EXHAUSTED)

            raise AssertionError("Unreachable revision state")
        except ContractError:
            record("failed", "invalid_contract")
            return finish(RunStatus.FAILED, "invalid_contract")
        except AgentFailure:
            record("failed", "adapter_failure")
            return finish(RunStatus.FAILED, "adapter_failure")
        except Exception:
            # Avoid leaking raw errors which may contain model requests or credentials.
            record("failed", "unexpected_backend_error")
            return finish(RunStatus.FAILED, "unexpected_backend_error")
