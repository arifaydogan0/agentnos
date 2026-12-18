"""Dependency-free core line-coverage gate using Python's documented tracing API.

This is line execution coverage, not branch coverage. Denominator is the union
of positive source lines in compiled code objects; docstrings are excluded.
Run from the repository root with PYTHONPATH=src.
"""
from __future__ import annotations

import ast
import dis
from pathlib import Path
import sys
import trace
import types
import unittest

CORE = ("domain", "engine", "workflow")
MINIMUM = 90.0


def executable_lines(path: Path) -> set[int]:
    source = path.read_text(encoding="utf-8")
    code = compile(source, str(path), "exec")
    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            value = body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                docstrings.update(range(body[0].lineno, body[0].end_lineno + 1))

    def visit(obj: types.CodeType) -> set[int]:
        lines = {line for _, line in dis.findlinestarts(obj) if line is not None and line > 0}
        for item in obj.co_consts:
            if isinstance(item, types.CodeType):
                lines.update(visit(item))
        return lines

    return visit(code) - docstrings


def main() -> int:
    tracer = trace.Trace(count=True, trace=False, ignoredirs=[sys.base_prefix])
    def tests():
        suite = unittest.defaultTestLoader.discover("tests")
        return unittest.TextTestRunner(verbosity=1).run(suite)

    result = tracer.runfunc(tests)
    counts = tracer.results().counts
    hits = total = 0
    for module in CORE:
        path = Path("src/agentnos", module + ".py").resolve()
        lines = executable_lines(path)
        covered = {line for line in lines if counts.get((str(path), line), 0)}
        hits += len(covered)
        total += len(lines)
        print(f"{module}: {len(covered)}/{len(lines)} lines; missing={sorted(lines-covered)}")
    percent = 100 * hits / total
    print(f"Core line coverage: {hits}/{total} = {percent:.2f}% (minimum {MINIMUM:.0f}%)")
    return 0 if result.wasSuccessful() and percent >= MINIMUM else 1


if __name__ == "__main__":
    raise SystemExit(main())
