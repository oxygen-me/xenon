"""Download models, validation and adapters must not depend on presentation."""

import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


class TestDownloadBoundaries(unittest.TestCase):
    def test_download_domain_validation_and_adapter_dependencies(self):
        root = Path(__file__).resolve().parents[1] / "xenon" / "features" / "downloads"
        namespace = "xenon.features.downloads"
        for layer in ("domain", "validation", "adapters"):
            # Selection uses the existing pure request validation functions.
            allowed = ("xenon.shared", f"{namespace}.domain", f"{namespace}.validation")
            if layer == "adapters":
                allowed += ("xenon.infrastructure", f"{namespace}.adapters")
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
