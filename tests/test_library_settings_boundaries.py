"""Library and settings models and stores remain independent of UI and native adapters."""

import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


class TestLibrarySettingsBoundaries(unittest.TestCase):
    def test_domain_and_persistence_dependencies(self):
        root = Path(__file__).resolve().parents[1] / "xenon" / "features"
        for feature in ("library", "settings"):
            namespace = f"xenon.features.{feature}"
            for layer in ("domain", "persistence"):
                allowed = ("xenon.shared", f"{namespace}.domain")
                if layer == "persistence":
                    allowed += (f"{namespace}.persistence",)
                for path in (root / feature / layer).rglob("*.py"):
                    for node in ast.walk(ast.parse(path.read_bytes())):
                        if isinstance(node, ast.ImportFrom):
                            name = node.module or ""
                            if node.level:
                                parent = ".".join((namespace, *path.relative_to(root / feature).parent.parts))
                                name = resolve_name("." * node.level + name, parent)
                            names = [name]
                        elif isinstance(node, ast.Import):
                            names = [alias.name for alias in node.names]
                        else:
                            continue
                        for name in names:
                            with self.subTest(path=path, dependency=name):
                                self.assertTrue(
                                    name.split(".")[0] in sys.stdlib_module_names
                                    or any(name == prefix or name.startswith(prefix + ".")
                                           for prefix in allowed),
                                    f"{feature}.{layer} must not import {name}",
                                )
