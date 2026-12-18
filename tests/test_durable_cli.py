from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

from agentnos.cli import main
from agentnos.storage import SqliteStore
from agentnos.workspace import Workspace
from support import repo_at

ADAPTER = """
import json, sys
from pathlib import Path
r=json.load(sys.stdin)
role=r['role']
if role=='architect':
    print(json.dumps({'steps':['Set answer to 42'],'risks':[]}))
elif role=='implementer':
    Path('answer.txt').write_text('41' if r['attempt']==1 else '42',encoding='utf-8')
    print(json.dumps({'summary':'Edited answer','evidence':['claim: check passed']}))
else:
    print(json.dumps({'decision':'accept','findings':[]}))
"""
VERIFY = "from pathlib import Path; assert Path('answer.txt').read_text() == '42'"


class DurableCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = repo_at(self.root / "repo")
        self.state = self.root / "state"
        self.task = self.root / "task.json"
        self.task.write_text(json.dumps({"objective":"Set answer to 42", "constraints": ["stay local"],
                                         "acceptance_criteria":["Answer is 42"]}))
        self.config = self.root / "config.json"
        self.spec = {
            "roles": {role: {"provider":"command","argv":[sys.executable,"-c",ADAPTER]}
                      for role in ("architect","implementer","reviewer")},
            "allowed_paths": ["answer.txt"],
            "checks": [{"argv":[sys.executable,"-c",VERIFY]}],
            "max_revisions": 2,
        }

    def invoke(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["workflow", "--state", str(self.state), *map(str,args)])
        self.assertNotIn("Traceback", err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def start(self):
        self.config.write_text(json.dumps(self.spec))
        code, out, err = self.invoke("start","--repo",self.repo,"--task",self.task,"--config",self.config)
        self.assertEqual(code, 0, err)
        return json.loads(out)["run_id"]

    def test_end_to_end_revision_verification_approval_export(self):
        (self.repo / "answer.txt").write_text("dirty original", encoding="utf-8")
        rid = self.start()
        code, _, err = self.invoke("run", rid)
        self.assertEqual(code, 4)
        self.assertIn("opt-in", err)
        self.assertEqual(SqliteStore(self.state).load(rid)[1]["calls"], 0)
        code, out, err = self.invoke("run",rid,"--allow-external")
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["stage"], "awaiting_approval")
        self.assertEqual(result["attempt"], 2)
        self.assertEqual(result["calls"], 4)
        self.assertFalse(result["rounds"][0]["verification"]["passed"])
        self.assertTrue(result["verification"]["passed"])
        self.assertEqual(result["verification"]["checks"][0]["returncode"], 0)
        destination = self.root / "approved"
        self.assertEqual(self.invoke("export",rid,"--destination",destination)[0], 4)
        self.assertFalse(destination.exists())
        self.assertIn("42", self.invoke("diff", rid)[1])
        self.assertEqual(self.invoke("approve",rid,"--digest",result["candidate"]["digest"])[0], 0)
        self.assertEqual(self.invoke("export",rid,"--destination",destination)[0], 0)
        self.assertEqual((destination / "answer.txt").read_text(), "42")
        self.assertEqual((destination / "untouched.txt").read_text(), "original")
        self.assertEqual((self.repo / "answer.txt").read_text(), "dirty original")
        self.assertEqual(self.invoke("export",rid,"--destination",destination)[0], 4)
        self.assertEqual(len(json.loads(self.invoke("list")[1])), 1)
        self.assertEqual(json.loads(self.invoke("show",rid)[1])["stage"], "approved")

    def test_scope_violation_blocks_candidate(self):
        self.spec["roles"]["implementer"]["argv"] = [sys.executable,"-c",
            "import pathlib,json; pathlib.Path('untouched.txt').write_text('bad'); print(json.dumps({'summary':'done','evidence':[]}))"]
        rid = self.start()
        code, out, _ = self.invoke("run",rid,"--allow-external")
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)["stage"], "failed")
        self.assertEqual((self.repo / "untouched.txt").read_text(), "original")

    def test_architect_write_attempt_fails(self):
        self.spec["roles"]["architect"]["argv"] = [sys.executable,"-c",
            "import pathlib,json; pathlib.Path('answer.txt').write_text('evil'); print(json.dumps({'steps':['x'],'risks':[]}))"]
        rid = self.start()
        code, out, _ = self.invoke("run",rid,"--allow-external")
        self.assertEqual(code, 4)
        self.assertEqual(json.loads(out)["calls"], 1)

    def test_candidate_tampering_blocks_approval(self):
        rid = self.start()
        _, out, _ = self.invoke("run",rid,"--allow-external")
        state = json.loads(out)
        workspace = Workspace(self.state)
        (workspace.snapshots / state["candidate"]["id"] / "answer.txt").write_text("tampered")
        self.assertEqual(self.invoke("approve",rid,"--digest",state["candidate"]["digest"])[0], 4)

    def test_mock_mode_and_resume(self):
        self.spec["roles"] = {role:{"provider":"mock"} for role in ("architect","implementer","reviewer")}
        self.spec["checks"] = []
        rid = self.start()
        self.assertEqual(json.loads(self.invoke("step",rid)[1])["stage"], "implement")
        self.assertTrue(json.loads(self.invoke("pause",rid)[1])["paused"])
        self.assertFalse(json.loads(self.invoke("resume",rid)[1])["paused"])
        result = json.loads(self.invoke("run",rid)[1])
        self.assertEqual(result["stage"], "awaiting_approval")
        self.assertEqual(result["verification"]["kind"], "synthetic_snapshot_only")

    def test_external_config_requires_check(self):
        self.spec["checks"] = []
        self.config.write_text(json.dumps(self.spec))
        code, _, err = self.invoke("start","--repo",self.repo,"--task",self.task,"--config",self.config)
        self.assertEqual(code, 4)
        self.assertIn("independent check", err)
        self.assertFalse(self.state.exists())

    def test_inside_source_state_rejected_before_creation(self):
        self.state = self.repo / "state"
        self.config.write_text(json.dumps(self.spec))
        self.assertEqual(self.invoke("start","--repo",self.repo,"--task",self.task,"--config",self.config)[0],4)
        self.assertFalse(self.state.exists())

    def test_mock_cannot_review_real_implementation(self):
        self.spec["roles"]["reviewer"] = {"provider":"mock"}
        self.config.write_text(json.dumps(self.spec))
        self.assertEqual(self.invoke("start","--repo",self.repo,"--task",self.task,"--config",self.config)[0],4)

    def test_reviewer_write_attempt_fails_after_successful_check(self):
        self.spec["roles"]["reviewer"]["argv"] = [sys.executable,"-c",
            "import pathlib,json; pathlib.Path('answer.txt').write_text('evil'); print(json.dumps({'decision':'accept','findings':[]}))"]
        rid = self.start()
        code, out, _ = self.invoke("run",rid,"--allow-external")
        self.assertEqual(code,4)
        self.assertTrue(json.loads(out)["verification"]["passed"])
        self.assertEqual(json.loads(out)["stage"],"failed")

    def test_approved_snapshot_tampering_blocks_export(self):
        rid = self.start()
        _, out, _ = self.invoke("run",rid,"--allow-external")
        state = json.loads(out)
        self.assertEqual(self.invoke("approve",rid,"--digest",state["candidate"]["digest"])[0],0)
        workspace = Workspace(self.state)
        (workspace.snapshots / state["candidate"]["id"] / "answer.txt").write_text("tampered")
        destination = self.root / "new_export"
        self.assertEqual(self.invoke("export",rid,"--destination",destination)[0],4)
        self.assertFalse(destination.exists())
