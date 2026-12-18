"""Immutable contracts used by the council and its adapters."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Mapping

PROTOCOL_VERSION = 1
MAX_TEXT = 16_000
MAX_ITEMS = 64
MAX_REVISIONS = 10


class ContractError(ValueError):
    """An agent or task returned an invalid contract."""


class Role(StrEnum):
    ARCHITECT = "architect"
    IMPLEMENTER = "implementer"
    REVIEWER = "reviewer"


class Decision(StrEnum):
    ACCEPT = "accept"
    REVISE = "revise"
    REJECT = "reject"


class RunStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXHAUSTED = "exhausted"
    FAILED = "failed"


def require_fields(value: Any, *, required: set[str], optional: set[str] | None = None) -> Mapping[str, Any]:
    """Reject missing or unexpected fields rather than silently ignoring them."""
    if not isinstance(value, dict):
        raise ContractError("Expected a JSON object")
    keys = set(value)
    optional = optional or set()
    if not required <= keys or keys - required - optional:
        raise ContractError("Missing or unexpected contract fields")
    return value


def require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise ContractError(f"{name} must be non-empty text of at most {MAX_TEXT} characters")
    return value.strip()


def require_texts(value: Any, name: str, *, nonempty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS or (nonempty and not value):
        raise ContractError(f"{name} must be a valid list of text values")
    return tuple(require_text(item, name) for item in value)


@dataclass(frozen=True, slots=True)
class Task:
    """The operator's scope and acceptance criteria; agents cannot replace it."""

    objective: str
    constraints: tuple[str, ...]
    acceptance_criteria: tuple[str, ...]

    def __post_init__(self) -> None:
        require_text(self.objective, "objective")
        if not isinstance(self.constraints, tuple) or not isinstance(self.acceptance_criteria, tuple):
            raise ContractError("Task constraints and criteria must be immutable tuples")
        require_texts(list(self.constraints), "constraints")
        require_texts(list(self.acceptance_criteria), "acceptance_criteria", nonempty=True)

    @classmethod
    def from_dict(cls, value: Any) -> Task:
        data = require_fields(value, required={"objective", "constraints", "acceptance_criteria"})
        return cls(
            require_text(data["objective"], "objective"),
            require_texts(data["constraints"], "constraints"),
            require_texts(data["acceptance_criteria"], "acceptance_criteria", nonempty=True),
        )


@dataclass(frozen=True, slots=True)
class Plan:
    steps: tuple[str, ...]
    risks: tuple[str, ...]

    @classmethod
    def from_dict(cls, value: Any) -> Plan:
        data = require_fields(value, required={"steps", "risks"})
        return cls(require_texts(data["steps"], "steps", nonempty=True),
                   require_texts(data["risks"], "risks"))


@dataclass(frozen=True, slots=True)
class Implementation:
    summary: str
    evidence: tuple[str, ...]

    @classmethod
    def from_dict(cls, value: Any) -> Implementation:
        data = require_fields(value, required={"summary", "evidence"})
        return cls(require_text(data["summary"], "summary"),
                   require_texts(data["evidence"], "evidence"))


@dataclass(frozen=True, slots=True)
class Review:
    decision: Decision
    findings: tuple[str, ...]

    @classmethod
    def from_dict(cls, value: Any) -> Review:
        data = require_fields(value, required={"decision", "findings"})
        try:
            decision = Decision(data["decision"])
        except (ValueError, TypeError) as exc:
            raise ContractError("Invalid reviewer decision") from exc
        return cls(decision, require_texts(data["findings"], "findings",
                                           nonempty=decision is not Decision.ACCEPT))


@dataclass(frozen=True, slots=True)
class AgentRequest:
    """A role-specific handoff. The engine alone controls the next state."""

    role: Role
    attempt: int
    task: Task
    plan: Plan | None = None
    implementation: Implementation | None = None
    previous_review: Review | None = None
    protocol_version: int = PROTOCOL_VERSION
