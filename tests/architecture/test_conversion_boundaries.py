"""Conversion domain and validation must remain independent of runtime adapters."""

import ast
from importlib.util import resolve_name
import sys
import unittest

from tests._paths import REPOSITORY_ROOT


class TestConversionBoundaries(unittest.TestCase):
    def test_domain_and_validation_dependencies(self):
        root = REPOSITORY_ROOT / "xenon" / "features" / "conversion"
        namespace = "xenon.features.conversion"
        for layer in ("domain", "validation"):
            allowed = ("xenon.shared", f"{namespace}.domain")
            if layer == "validation":
                allowed += (f"{namespace}.validation",)
            for path in (root / layer).rglob("*.py"):
                for node in ast.walk(ast.parse(path.read_bytes())):
                    if isinstance(node, ast.ImportFrom):
                        name = node.module or ""
                        if node.level:
                            parent = ".".join((namespace, *path.relative_to(root).parent.parts))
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
                                f"{layer} must not import {name}",
                            )
