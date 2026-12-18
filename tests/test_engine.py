import unittest

from agentnos.adapters.demo import DEMO_TASK, DemoBackend
from agentnos.domain import ContractError, Decision, Role, RunStatus, Task
from agentnos.engine import Council
from agentnos.ports import AgentFailure


class ScriptedBackend:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def invoke(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


VALID_PLAN = {"steps": ["Implement task"], "risks": []}
VALID_IMPLEMENTATION = {"summary": "Work complete", "evidence": ["Unit test"]}
ACCEPT = {"decision": "accept", "findings": []}
REVISE = {"decision": "revise", "findings": ["Add a missing case"]}
REJECT = {"decision": "reject", "findings": ["Out of scope"]}


class CouncilTests(unittest.TestCase):
    def make_council(self, *, plan=VALID_PLAN, builds=None, reviews=None, budget=2):
        backends = {
            Role.ARCHITECT: ScriptedBackend([plan]),
            Role.IMPLEMENTER: ScriptedBackend(builds or [VALID_IMPLEMENTATION]),
            Role.REVIEWER: ScriptedBackend(reviews or [ACCEPT]),
        }
        return Council(backends, max_revisions=budget), backends

    def test_acceptance_requires_reviewer(self):
        council, backends = self.make_council()
        result = council.run(DEMO_TASK)
        self.assertIs(result.status, RunStatus.ACCEPTED)
        self.assertIs(result.review.decision, Decision.ACCEPT)
        self.assertEqual(len(backends[Role.REVIEWER].requests), 1)
        self.assertEqual(len(result.rounds), 1)

    def test_revision_is_bounded_and_retains_evidence(self):
        council, backends = self.make_council(
            builds=[VALID_IMPLEMENTATION, VALID_IMPLEMENTATION], reviews=[REVISE, ACCEPT])
        result = council.run(DEMO_TASK)
        self.assertIs(result.status, RunStatus.ACCEPTED)
        self.assertEqual(len(backends[Role.ARCHITECT].requests), 1)
        second = backends[Role.IMPLEMENTER].requests[1]
        self.assertEqual(second.previous_review.findings, ("Add a missing case",))
        self.assertIs(second.task, DEMO_TASK)
        self.assertEqual(len(result.rounds), 2)
        self.assertIs(result.rounds[0].review.decision, Decision.REVISE)

    def test_exhausted_does_not_accept(self):
        council, backends = self.make_council(
            builds=[VALID_IMPLEMENTATION, VALID_IMPLEMENTATION], reviews=[REVISE, REVISE], budget=1)
        result = council.run(DEMO_TASK)
        self.assertIs(result.status, RunStatus.EXHAUSTED)
        self.assertEqual(len(backends[Role.IMPLEMENTER].requests), 2)

    def test_zero_revision_limit(self):
        council, backends = self.make_council(reviews=[REVISE], budget=0)
        self.assertIs(council.run(DEMO_TASK).status, RunStatus.EXHAUSTED)
        self.assertEqual(len(backends[Role.IMPLEMENTER].requests), 1)

    def test_rejection_is_terminal(self):
        council, backends = self.make_council(reviews=[REJECT])
        self.assertIs(council.run(DEMO_TASK).status, RunStatus.REJECTED)
        self.assertEqual(len(backends[Role.IMPLEMENTER].requests), 1)

    def test_invalid_review_fails_closed(self):
        council, _ = self.make_council(reviews=[{"decision": "approved", "findings": []}])
        result = council.run(DEMO_TASK)
        self.assertIs(result.status, RunStatus.FAILED)
        self.assertEqual(result.error, "invalid_contract")

    def test_invalid_plan_blocks_implementation(self):
        council, backends = self.make_council(plan={"steps": [], "risks": []})
        self.assertIs(council.run(DEMO_TASK).status, RunStatus.FAILED)
        self.assertEqual(backends[Role.IMPLEMENTER].requests, [])

    def test_implementer_cannot_add_a_verdict(self):
        council, backends = self.make_council(builds=[{**VALID_IMPLEMENTATION, "decision": "accept"}])
        self.assertIs(council.run(DEMO_TASK).status, RunStatus.FAILED)
        self.assertEqual(backends[Role.REVIEWER].requests, [])

    def test_failure_after_revision_preserves_finished_round(self):
        council, _ = self.make_council(builds=[VALID_IMPLEMENTATION, AgentFailure("secret")],
                                       reviews=[REVISE])
        result = council.run(DEMO_TASK)
        self.assertIs(result.status, RunStatus.FAILED)
        self.assertIsNone(result.implementation)
        self.assertIsNone(result.review)
        self.assertEqual(len(result.rounds), 1)
        self.assertNotIn("secret", str(result.to_dict()))

    def test_unexpected_adapter_error_is_sanitized(self):
        council, _ = self.make_council(plan=RuntimeError("sensitive provider payload"))
        result = council.run(DEMO_TASK)
        self.assertEqual(result.error, "unexpected_backend_error")
        self.assertNotIn("sensitive provider", str(result.to_dict()))

    def test_role_coverage_and_revision_budget_are_validated(self):
        with self.assertRaises(ValueError):
            Council({})
        backends = {role: DemoBackend() for role in Role}
        for budget in (-1, 11, True, 1.5):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                Council(backends, max_revisions=budget)

    def test_events_are_ordered_and_runs_independent(self):
        council = Council({role: DemoBackend() for role in Role})
        first, second = council.run(DEMO_TASK), council.run(DEMO_TASK)
        for result in (first, second):
            self.assertEqual([e.sequence for e in result.events], list(range(1, len(result.events) + 1)))
            self.assertEqual(result.events[-1].detail, "accepted")
        self.assertNotEqual(first.run_id, second.run_id)
        self.assertEqual(len(first.events), len(second.events))

    def test_task_contract_strict(self):
        for payload in [
            {"objective": "", "constraints": [], "acceptance_criteria": ["a"]},
            {"objective": "a", "constraints": [], "acceptance_criteria": []},
            {"objective": "a", "constraints": [], "acceptance_criteria": ["a"], "extra": 1},
        ]:
            with self.subTest(payload=payload), self.assertRaises(ContractError):
                Task.from_dict(payload)


if __name__ == "__main__":
    unittest.main()
