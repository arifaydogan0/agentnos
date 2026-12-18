import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from agentnos.adapters.command import CommandBackend, CommandConfig
from agentnos.adapters.demo import DEMO_TASK
from agentnos.domain import AgentRequest, ContractError, Role
from agentnos.ports import AgentFailure


class CommandBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.request = AgentRequest(Role.ARCHITECT, 0, DEMO_TASK)

    def make_backend(self, script, *, timeout=5, env_allowlist=()):
        return CommandBackend(CommandConfig((sys.executable, "-c", script), timeout, env_allowlist),
                              cwd=Path(self.tmp.name))

    def test_json_request_and_response(self):
        backend = self.make_backend("import json,sys; x=json.load(sys.stdin); print(json.dumps(x))")
        answer = backend.invoke(self.request)
        self.assertEqual(answer["role"], "architect")
        self.assertEqual(answer["protocol_version"], 1)

    def test_unlisted_environment_variables_are_not_forwarded(self):
        name = "AGENTNOS_TEST_UNUSED_SECRET"
        old = os.environ.get(name)
        os.environ[name] = "private"
        self.addCleanup(lambda: os.environ.pop(name, None) if old is None else os.environ.__setitem__(name, old))
        script = f"import json,os; print(json.dumps({{'present':{name!r} in os.environ}}))"
        self.assertEqual(self.make_backend(script).invoke(self.request), {"present": False})
        self.assertEqual(self.make_backend(script, env_allowlist=(name,)).invoke(self.request), {"present": True})

    def test_shell_characters_are_literals(self):
        args = (sys.executable, "-c", "import sys,json; print(json.dumps({'arg':sys.argv[1]}))", "a && echo b")
        backend = CommandBackend(CommandConfig(args), cwd=Path(self.tmp.name))
        self.assertEqual(backend.invoke(self.request), {"arg": "a && echo b"})

    def test_malformed_output_and_nonzero_exit_fail(self):
        for script in ("print('not json')", "print('[]')", "raise SystemExit(17)"):
            with self.subTest(script=script), self.assertRaises(AgentFailure):
                self.make_backend(script).invoke(self.request)

    def test_timeout_fails(self):
        with self.assertRaises(AgentFailure):
            self.make_backend("import time; time.sleep(2)", timeout=0.1).invoke(self.request)

    def test_non_numeric_or_invalid_configuration_rejected(self):
        for data in (
            {"argv": "python -c anything"}, {"argv": []},
            {"argv": ["python"], "timeout_seconds": float("nan")},
            {"argv": ["python"], "env_allowlist": ["KEY=value"]},
            {"argv": ["python"], "unknown": True},
        ):
            with self.subTest(data=data), self.assertRaises(ContractError):
                CommandConfig.from_dict(data)


if __name__ == "__main__":
    unittest.main()
