"""Offline deterministic adapter used to demonstrate the orchestration contract."""

from typing import Any

from ..domain import AgentRequest, Role, Task

DEMO_TASK = Task(
    objective="Design a tiny temperature conversion example.",
    constraints=("No network access", "No external dependencies", "Do not deploy"),
    acceptance_criteria=("Specify Celsius to Fahrenheit conversion",
                         "Include exact reference cases for 0 and 100 Celsius"),
)


class DemoBackend:
    """Synthetic responses; this adapter does not invoke an AI model or edit files."""

    def invoke(self, request: AgentRequest) -> dict[str, Any]:
        return demo_response(request.role, request.attempt)


def demo_response(role: Role, attempt: int) -> dict[str, Any]:
    if role is Role.ARCHITECT:
        return {"steps": ["Define conversion formula", "Verify reference cases"],
                "risks": ["Avoid integer truncation"]}
    if role is Role.IMPLEMENTER:
        evidence = ["0 C -> 32 F"]
        if attempt >= 2:
            evidence.append("100 C -> 212 F")
        return {"summary": "Synthetic proposal: fahrenheit = celsius * 9 / 5 + 32",
                "evidence": evidence}
    if attempt == 1:
        return {"decision": "revise", "findings": ["Include reference case for 100 C"]}
    return {"decision": "accept", "findings": []}
