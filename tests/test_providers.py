import json
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from agentnos.adapters.demo import DEMO_TASK
from agentnos.adapters.process import ProcessResult, environment, execute, strict_json, resolve_executable
from agentnos.adapters.providers import CliProvider, ProviderConfig, role_schema
from agentnos.domain import AgentRequest, ContractError, Role
from agentnos.ports import AgentFailure


class ProviderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)

    def test_codex_structured_output_and_permissions(self):
        def fake(argv, **kwargs):
            self.assertIn("--ignore-user-config", argv)
            self.assertIn("--ephemeral", argv)
            self.assertEqual(argv[argv.index("--sandbox") + 1], "read-only")
            self.assertEqual(argv[argv.index("-a") + 1], "never")
            self.assertIn('model_reasoning_effort="high"', argv)
            self.assertIn("operator task", kwargs["payload"].decode())
            schema = json.loads(Path(argv[argv.index("--output-schema") + 1]).read_text())
            self.assertEqual(schema, role_schema(Role.ARCHITECT))
            Path(argv[argv.index("-o") + 1]).write_text('{"steps":["Plan"],"risks":[]}')
            return ProcessResult(0, b'{"type":"turn.completed","usage":{"input_tokens":23}}\n', 0.01)
        provider = CliProvider(ProviderConfig("codex", "codex", effort="high"), cwd=self.cwd)
        with patch("agentnos.adapters.providers.execute", side_effect=fake):
            self.assertEqual(provider.invoke(AgentRequest(Role.ARCHITECT, 0, DEMO_TASK))["steps"], ["Plan"])
        self.assertEqual(provider.metrics, {"input_tokens": 23})

    def test_codex_failed_turn_and_missing_output_fail(self):
        provider = CliProvider(ProviderConfig("codex", "codex"), cwd=self.cwd)
        for raw in (b'{"type":"turn.failed"}', b'{"type":"turn.completed"}', b'bad'):
            with self.subTest(raw=raw), patch("agentnos.adapters.providers.execute", return_value=ProcessResult(0, raw, 0)):
                with self.assertRaises(AgentFailure):
                    provider.invoke(AgentRequest(Role.REVIEWER, 1, DEMO_TASK))

    def test_claude_envelope_and_role_tool_limits(self):
        def fake(argv, **kwargs):
            self.assertIn("--restricted", argv)
            self.assertIn("--strict-mcp-config", argv)
            self.assertIn("--disallowedTools", argv)
            self.assertEqual(argv[argv.index("--permission-mode")+1], "acceptEdits")
            self.assertNotIn("Bash", argv[argv.index("--tools")+1])
            self.assertIn("--max-budget-usd", argv)
            return ProcessResult(0, json.dumps({"type": "result", "subtype": "success",
                "is_error": False, "structured_output": {"summary":"done","evidence":[]},
                "usage":{"output_tokens": 50}, "total_cost_usd": 0.02}).encode(), 0.01)
        provider = CliProvider(ProviderConfig("claude", "claude", max_budget_usd=1), cwd=self.cwd)
        with patch("agentnos.adapters.providers.execute", side_effect=fake):
            self.assertEqual(provider.invoke(AgentRequest(Role.IMPLEMENTER, 1, DEMO_TASK))["summary"], "done")
        self.assertEqual(provider.metrics["estimated_cost_usd"], 0.02)

    def test_claude_error_no_prose_fallback(self):
        provider = CliProvider(ProviderConfig("claude", "claude"), cwd=self.cwd)
        for code, result in ((1, {}), (0, {"type": "result", "subtype": "error_max_turns", "is_error": True}),
                             (0, {"type":"result","subtype":"success","is_error":False,"result":"{}"})):
            with self.subTest(code=code, result=result), patch("agentnos.adapters.providers.execute",
                        return_value=ProcessResult(code, json.dumps(result).encode(), 0)):
                with self.assertRaises(AgentFailure):
                    provider.invoke(AgentRequest(Role.REVIEWER, 1, DEMO_TASK))

    def test_provider_invalid_config(self):
        for config in ({"provider":"unknown"}, {"provider":"codex","effort":"max"},
                       {"provider":"claude","effort":["high"]}, {"provider":"codex","max_budget_usd":1},
                       {"provider":"claude","model":"--danger"}, {"provider":"claude","max_turns":0},
                       {"provider":"codex","timeout_seconds":float("inf")}):
            with self.subTest(config=config), self.assertRaises(ContractError):
                ProviderConfig.from_dict(config)

    def test_bounded_process_output_and_strict_json(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":1e999}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                strict_json(raw)
        with self.assertRaises(AgentFailure):
            execute([sys.executable,"-c","print('x'*1000000)"], cwd=self.cwd,
                    env=environment(), output_limit=1024, timeout=5)
        with self.assertRaises(AgentFailure):
            execute(["agentnos-nonexistent-tool"], cwd=self.cwd, env=environment(), timeout=1)
        result = execute([sys.executable,"-c","print('ok')"], cwd=self.cwd, env=environment(), timeout=5)
        self.assertEqual(result.stdout.strip(), b"ok")

    def test_relative_executable_uses_effect_cwd(self):
        # Check the platform-independent lookup path, without running arbitrary
        # copied binaries; POSIX also exercises a real repository-local script.
        target = self.cwd / ("checker.exe" if os.name == "nt" else "checker")
        with patch("agentnos.adapters.process.shutil.which", return_value=str(target)) as finder:
            name = "." + os.sep + target.name
            self.assertEqual(resolve_executable(name,self.cwd,environment()),str(target.resolve()))
            self.assertEqual(Path(finder.call_args.args[0]).resolve(),target.resolve())
        with patch("agentnos.adapters.process.shutil.which", return_value=str(target)) as finder:
            resolve_executable(target.name,self.cwd,{"PATH":"."})
            self.assertEqual(Path(finder.call_args.args[0]).resolve(),target.resolve())
        if os.name == "posix":
            target.write_text("#!/bin/sh\nprintf 'candidate'",encoding="utf-8")
            target.chmod(0o700)
            result = execute(["./checker"],cwd=self.cwd,env=environment(),timeout=5)
            self.assertEqual(result.stdout,b"candidate")
