"""Model and transport boundary."""

from __future__ import annotations

from typing import Any, Protocol

from .domain import AgentRequest


class AgentFailure(RuntimeError):
    """Adapter failure; engine deliberately does not expose raw provider errors."""


class AgentBackend(Protocol):
    """Return a role-specific JSON-compatible object for a single handoff."""

    def invoke(self, request: AgentRequest) -> dict[str, Any]:
        ...
