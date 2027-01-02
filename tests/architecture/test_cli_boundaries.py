"""Console code must not import the GUI or its composition entry point."""

import ast
import unittest

from tests._paths import REPOSITORY_ROOT


class TestCliBoundaries(unittest.TestCase):
    def test_cli_never_imports_gui(self):
        forbidden = (
            "xenon.gui", "xenon.application.bootstrap", "xenon.__main__",
            "PySide6.QtWidgets", "PySide6.QtGui", "PySide6.QtMultimedia",
        )
        for path in (REPOSITORY_ROOT / "xenon" / "cli").rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    with self.subTest(path=path, dependency=name):
                        self.assertFalse(any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden))
