from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from agentnos.cli import main


class CliTests(unittest.TestCase):
    def invoke(self, *args):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, out.getvalue(), err.getvalue()

    def test_demo_is_complete_and_json(self):
        code, out, _ = self.invoke("demo")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["status"], "accepted")
        self.assertEqual([x["review"]["decision"] for x in data["rounds"]], ["revise", "accept"])

    def test_report_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo.report.json"
            code, out, _ = self.invoke("demo", "--report", str(path))
            self.assertEqual(code, 0)
            self.assertEqual(path.read_text(encoding="utf-8"), out)
            before = path.read_bytes()
            code, _, _ = self.invoke("demo", "--report", str(path))
            self.assertEqual(code, 4)
            self.assertEqual(path.read_bytes(), before)

    def test_exhausted_returns_documented_exit_code(self):
        code, out, _ = self.invoke("demo", "--max-revisions", "0")
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out)["status"], "exhausted")

    def test_invalid_config_fails_without_stacktrace(self):
        code, _, err = self.invoke("run", "--task", "nonexistent.json", "--config", "bad.json")
        self.assertEqual(code, 4)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
