"""Dependency boundaries for the shared native infrastructure."""
import ast
from importlib.util import resolve_name
from pathlib import Path
import unittest


class TestInfrastructureBoundaries(unittest.TestCase):
    def test_shared_native_adapters_have_no_feature_or_gui_dependencies(self):
        root = Path(__file__).resolve().parents[1] / "xenon" / "infrastructure"
        for package in ("network", "processes", "media"):
            for path in (root / package).rglob("*.py"):
                for node in ast.walk(ast.parse(path.read_bytes())):
                    if isinstance(node, ast.ImportFrom):
                        name = node.module or ""
                        if node.level:
                            parent = ".".join(("xenon", "infrastructure",
                                               *path.relative_to(root).parent.parts))
                            name = resolve_name("." * node.level + name, parent)
                        names = [name]
                    elif isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    else:
                        continue
                    for name in names:
                        with self.subTest(path=path, dependency=name):
                            # Locator relocation is a separate migration batch.
                            if package == "media" and name == "xenon.tools.ffmpeg_locator":
                                continue
                            if name == "xenon" or name.startswith("xenon."):
                                self.assertTrue(
                                    name.startswith(("xenon.shared.", "xenon.infrastructure."))
                                    or name in ("xenon.shared", "xenon.infrastructure")
                                )
                            self.assertNotEqual(name.split(".")[0], "PySide6")
