"""Regression tests for the repository-wide docstring requirement."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOTS = (ROOT / "discord", ROOT / "telegram", ROOT / "tests")


def _has_yield(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return whether a function contains a yield expression.

    Args:
        node: Function syntax tree node.

    Returns:
        ``True`` when the function is a generator.
    """
    return any(
        isinstance(child, (ast.Yield, ast.YieldFrom)) for child in ast.walk(node)
    )


class DocstringTests(unittest.TestCase):
    """Enforce non-empty Google-style docstrings throughout the project."""

    def test_every_python_file_has_a_docstring(self) -> None:
        """Require a non-empty module docstring for every Python file."""
        missing = []
        for python_root in PYTHON_ROOTS:
            for path in python_root.rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                if not (ast.get_docstring(tree) or "").strip():
                    missing.append(str(path.relative_to(ROOT)))
        self.assertEqual(
            [], missing, "Missing module docstrings:\n" + "\n".join(missing)
        )

    def test_every_function_and_class_has_a_docstring(self) -> None:
        """Require a docstring for every class, method, and function."""
        missing = []
        for python_root in PYTHON_ROOTS:
            for path in python_root.rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if (
                        isinstance(
                            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                        )
                        and not (ast.get_docstring(node) or "").strip()
                    ):
                        missing.append(
                            f"{path.relative_to(ROOT)}:{node.lineno}:{node.name}"
                        )
        self.assertEqual([], missing, "Missing docstrings:\n" + "\n".join(missing))

    def test_parameterized_functions_use_google_args_sections(self) -> None:
        """Require an Args section whenever a callable accepts public arguments."""
        invalid = []
        for python_root in PYTHON_ROOTS:
            for path in python_root.rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    arguments = [
                        argument.arg
                        for argument in (*node.args.posonlyargs, *node.args.args)
                        if argument.arg not in {"self", "cls"}
                    ]
                    arguments.extend(argument.arg for argument in node.args.kwonlyargs)
                    if node.args.vararg:
                        arguments.append(node.args.vararg.arg)
                    if node.args.kwarg:
                        arguments.append(node.args.kwarg.arg)
                    docstring = ast.get_docstring(node) or ""
                    if arguments and "Args:" not in docstring:
                        invalid.append(
                            f"{path.relative_to(ROOT)}:{node.lineno}:{node.name}"
                        )
        self.assertEqual([], invalid, "Missing Args sections:\n" + "\n".join(invalid))

    def test_generators_use_google_yields_sections(self) -> None:
        """Require a Yields section for every synchronous or async generator."""
        invalid = []
        for python_root in PYTHON_ROOTS:
            for path in python_root.rglob("*.py"):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        docstring = ast.get_docstring(node) or ""
                        if _has_yield(node) and "Yields:" not in docstring:
                            invalid.append(
                                f"{path.relative_to(ROOT)}:{node.lineno}:{node.name}"
                            )
        self.assertEqual([], invalid, "Missing Yields sections:\n" + "\n".join(invalid))


if __name__ == "__main__":
    unittest.main()
