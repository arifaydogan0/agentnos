"""Agentnos: explicit roles, bounded revisions and auditable decisions."""

from .domain import Decision, Role, RunStatus, Task
from .engine import Council, CouncilResult
from .ports import AgentBackend, AgentFailure

__all__ = [
    "AgentBackend", "AgentFailure", "Council", "CouncilResult",
    "Decision", "Role", "RunStatus", "Task",
]

__version__ = "1.0.0rc1"
