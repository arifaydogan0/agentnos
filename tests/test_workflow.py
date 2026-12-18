from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from threading import Event, Thread
import unittest
from unittest.mock import patch

from agentnos.adapters.demo import DEMO_TASK
from agentnos.domain import Role
from agentnos.ports import AgentFailure
from agentnos.storage import SqliteStore
from agentnos.workflow import EffectResult, Stage, Workflow, WorkflowError, new_state

PLAN = {"steps": ["Implement"], "risks": []}
BUILD = {"summary": "Implemented", "evidence": ["agent says tests passed"]}
ACCEPT = {"decision": "accept", "findings": []}
REVISE = {"decision": "revise", "findings": ["Improve"]}
REJECT = {"decision": "reject", "findings": ["Outside scope"]}
BASE = {"id": "base", "digest": "a" * 64}
CANDIDATE = {"id": "candidate", "digest": "b" * 64}


class FakeEffects:
    def __init__(self, reviews=None, checks=None):
        self.reviews = list(reviews or [ACCEPT])
        self.checks = list(checks or [True])
        self.requests = []
        self.approvals = 0

    def agent(self, state, request, timeout):
        self.requests.append(request)
        if request.role is Role.ARCHITECT:
            return EffectResult(PLAN, metrics={"input_tokens": 17})
        if request.role is Role.IMPLEMENTER:
            return EffectResult(BUILD, CANDIDATE, ())
        return EffectResult(self.reviews.pop(0))

    def verify(self, state, timeout):
        return {"passed": self.checks.pop(0), "candidate_digest": state["candidate"]["digest"]}

    def validate_approval(self, state):
        self.approvals += 1


class DurableTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = SqliteStore(self.root)

    def make(self, *, effects=None, revisions=2, calls=7, seconds=60):
        state = new_state(DEMO_TASK, {}, baseline=BASE, commit="abc",
                          max_revisions=revisions, max_calls=calls, deadline_seconds=seconds)
        self.store.create(state)
        self.effects = effects or FakeEffects()
        return Workflow(self.store, self.effects), state["run_id"]

    def test_acceptance_requires_verification_and_operator_digest(self):
        flow, rid = self.make()
        result = flow.run(rid)
        self.assertEqual(result["stage"], Stage.AWAIT_APPROVAL)
        self.assertEqual(result["calls"], 3)
        self.assertEqual(result["verification"]["candidate_digest"], CANDIDATE["digest"])
        with self.assertRaises(WorkflowError):
            flow.approve(rid, expected_digest="wrong", accept=True)
        self.assertEqual(flow.approve(rid, expected_digest=CANDIDATE["digest"], accept=True)["stage"],
                         Stage.APPROVED)
        self.assertEqual(self.effects.approvals, 1)
        with self.assertRaises(WorkflowError):
            flow.approve(rid, expected_digest=CANDIDATE["digest"], accept=True)

    def test_revision_keeps_scope_and_previous_findings(self):
        flow, rid = self.make(effects=FakeEffects(reviews=[REVISE, ACCEPT], checks=[True, True]))
        result = flow.run(rid)
        self.assertEqual(result["stage"], Stage.AWAIT_APPROVAL)
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(len(result["rounds"]), 2)
        second = self.effects.requests[3]
        self.assertEqual(second.role, Role.IMPLEMENTER)
        self.assertEqual(second.task, DEMO_TASK)
        self.assertEqual(second.previous_review.findings, ("Improve",))
        self.assertEqual(result["calls"], 5)

    def test_failed_verification_never_calls_reviewer(self):
        flow, rid = self.make(effects=FakeEffects(checks=[False]), revisions=0)
        result = flow.run(rid)
        self.assertEqual(result["stage"], Stage.EXHAUSTED)
        self.assertFalse(result["rounds"][0]["verification"]["passed"])
        self.assertEqual([r.role for r in self.effects.requests], [Role.ARCHITECT, Role.IMPLEMENTER])

    def test_failed_check_can_be_repaired(self):
        flow, rid = self.make(effects=FakeEffects(checks=[False, True]))
        result = flow.run(rid)
        self.assertEqual(result["stage"], Stage.AWAIT_APPROVAL)
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(result["calls"], 4)

    def test_reviewer_rejects(self):
        flow, rid = self.make(effects=FakeEffects(reviews=[REJECT]))
        self.assertEqual(flow.run(rid)["stage"], Stage.REJECTED)

    def test_operator_can_reject_accepted_candidate(self):
        flow, rid = self.make()
        flow.run(rid)
        self.assertEqual(flow.approve(rid, expected_digest=CANDIDATE["digest"], accept=False)["stage"],
                         Stage.REJECTED)
        self.assertEqual(self.effects.approvals, 0)

    def test_pausing_between_steps_and_reopening_db(self):
        flow, rid = self.make()
        self.assertEqual(flow.advance(rid)["stage"], Stage.IMPLEMENT)
        flow.pause(rid, True)
        self.assertTrue(flow.run(rid)["paused"])
        with self.assertRaises(WorkflowError):
            flow.advance(rid)
        replacement = Workflow(SqliteStore(self.root), self.effects)
        replacement.pause(rid, False)
        self.assertEqual(replacement.run(rid)["stage"], Stage.AWAIT_APPROVAL)

    def test_interrupt_claim_is_durable_and_not_replayed(self):
        flow, rid = self.make()
        with patch.object(self.effects, "agent", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                flow.advance(rid)
        state = flow.run(rid)
        self.assertIsNotNone(state["lease"])
        self.assertEqual(state["calls"], 1)
        with self.assertRaises(WorkflowError):
            flow.pause(rid, True)
        with self.assertRaises(WorkflowError):
            flow.recover(rid, confirm_stopped=False)
        recovered = flow.recover(rid, confirm_stopped=True)
        self.assertTrue(recovered["paused"])
        self.assertIsNone(recovered["lease"])
        self.assertEqual(recovered["calls"], 1)
        flow.pause(rid, False)
        self.assertEqual(flow.run(rid)["calls"], 4)

    def test_concurrent_stale_write_rejected(self):
        _, rid = self.make()
        version, first = self.store.load(rid)
        _, stale = self.store.load(rid)
        first["paused"] = True
        self.store.compare_and_swap(rid, version, first)
        with self.assertRaises(WorkflowError):
            self.store.compare_and_swap(rid, version, stale)
        self.assertTrue(self.store.load(rid)[1]["paused"])

    def test_call_budget_and_deadline(self):
        flow, rid = self.make(calls=1)
        self.assertEqual(flow.run(rid)["error"], "call_budget_exhausted")
        other, oid = self.make(seconds=-1)
        self.assertEqual(other.run(oid)["error"], "deadline_exceeded")

    def test_invalid_contract_failure_sanitized(self):
        flow, rid = self.make()
        with patch.object(self.effects, "agent", return_value=EffectResult({"steps": []})):
            result = flow.run(rid)
        self.assertEqual(result["error"], "invalid_contract")
        self.assertEqual(result["stage"], Stage.FAILED)
        self.assertIsNone(result["lease"])

    def test_expected_and_unexpected_effect_errors(self):
        for exception, expected in ((AgentFailure("SECRET"), "effect_failed"),
                                    (RuntimeError("SECRET"), "unexpected_effect_error")):
            with self.subTest(expected=expected):
                flow, rid = self.make()
                with patch.object(self.effects, "agent", side_effect=exception):
                    result = flow.run(rid)
                self.assertEqual(result["error"], expected)
                self.assertNotIn("SECRET", json.dumps(result))

    def test_verification_must_bind_to_candidate(self):
        flow, rid = self.make()
        with patch.object(self.effects, "verify", return_value={"passed": True, "candidate_digest": "old"}):
            self.assertEqual(flow.run(rid)["error"], "effect_failed")

    def test_missing_candidate_fails_closed(self):
        flow, rid = self.make()
        flow.advance(rid)
        with patch.object(self.effects, "agent", return_value=EffectResult(BUILD)):
            self.assertEqual(flow.run(rid)["stage"], Stage.FAILED)

    def test_approval_cannot_bypass_failed_evidence(self):
        flow, rid = self.make()
        flow.run(rid)
        version, state = self.store.load(rid)
        state["verification"]["passed"] = False
        self.store.compare_and_swap(rid, version, state)
        with self.assertRaises(WorkflowError):
            flow.approve(rid, expected_digest=CANDIDATE["digest"], accept=True)

    def test_history_events_and_schema_version(self):
        flow, rid = self.make()
        state = flow.run(rid)
        self.assertEqual([e["sequence"] for e in state["events"]], list(range(1, len(state["events"]) + 1)))
        self.assertEqual(self.store.summaries()[0]["run_id"], rid)
        self.assertEqual(self.store.recent()[0]["schema_version"], 1)
        with closing(sqlite3.connect(self.store.path)) as db:
            db.execute("PRAGMA user_version=99")
            db.commit()
        with self.assertRaises(WorkflowError):
            SqliteStore(self.root)

    def test_overlapping_workers_cannot_claim_same_effect(self):
        flow, rid = self.make()
        entered, release = Event(), Event()
        original = self.effects.agent
        errors = []
        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise AssertionError("test timed out")
            return original(*args)
        def worker():
            try:
                flow.advance(rid)
            except Exception as exc:
                errors.append(exc)
        with patch.object(self.effects,"agent",side_effect=slow):
            thread = Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(WorkflowError):
                    Workflow(SqliteStore(self.root),self.effects).advance(rid)
                self.assertEqual(self.store.load(rid)[1]["calls"],1)
            finally:
                release.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertEqual(self.store.load(rid)[1]["stage"],Stage.IMPLEMENT)
