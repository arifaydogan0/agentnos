import ast
from pathlib import Path
import unittest


class ArchitectureTests(unittest.TestCase):
    def test_core_has_no_outward_imports(self):
        source = Path(__file__).resolve().parents[1] / "src" / "agentnos"
        forbidden = {"adapters", "storage", "workspace", "local", "config", "cli", "workflow_cli",
                     "dashboard", "sqlite3", "subprocess", "http", "socket"}
        for module in ("domain", "ports", "engine", "workflow"):
            tree = ast.parse((source / (module + ".py")).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    parts = set((node.module or "").split("."))
                    self.assertFalse(parts & forbidden, (module, node.module))
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(set(alias.name.split(".")) & forbidden, (module, alias.name))
