"""Guard against undefined global names that unit tests may never execute.

A missing import inside a rarely-executed branch (for example the CLI wrapper
around the collector) surfaces as ``NameError`` at runtime. This static check
catches that class of bug for every module of the package.
"""
import ast
import builtins
import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
MODULES = sorted((BASE_DIR / "collection").glob("*.py"))
BUILTINS = set(dir(builtins)) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__",
    "__loader__", "__builtins__",
}


def _module_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _local_names(node: ast.AST) -> set[str]:
    names = {arg.arg for arg in node.args.args + node.args.kwonlyargs + node.args.posonlyargs}
    if node.args.vararg:
        names.add(node.args.vararg.arg)
    if node.args.kwarg:
        names.add(node.args.kwarg.arg)
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
            names.add(sub.id)
        elif isinstance(sub, (ast.Import, ast.ImportFrom)):
            names.update((alias.asname or alias.name).split(".")[0] for alias in sub.names)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and sub is not node:
            names.add(sub.name)
        elif isinstance(sub, ast.ExceptHandler) and sub.name:
            names.add(sub.name)
        elif isinstance(sub, ast.comprehension) and isinstance(sub.target, ast.Name):
            names.add(sub.target.id)
        elif isinstance(sub, ast.Lambda):
            arguments = sub.args
            names.update(arg.arg for arg in arguments.args + arguments.kwonlyargs + arguments.posonlyargs)
            if arguments.vararg:
                names.add(arguments.vararg.arg)
            if arguments.kwarg:
                names.add(arguments.kwarg.arg)
    return names


def undefined_names(path: Path) -> list[tuple[str, str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    module_names = _module_names(tree)
    problems: list[tuple[str, str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        local = _local_names(node)
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                if sub.id not in local and sub.id not in module_names and sub.id not in BUILTINS:
                    problems.append((node.name, sub.id, sub.lineno))
    return problems


class UndefinedNameTests(unittest.TestCase):
    def test_every_module_has_defined_global_names(self):
        failures = [
            f"{path.name}:{line} {func}() -> {name}"
            for path in MODULES
            for func, name, line in undefined_names(path)
        ]
        self.assertEqual(failures, [], "undefined names found:\n" + "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
