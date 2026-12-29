"""Presentation code must not pull in GUI composition or feature views by accident."""

import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1] / "xenon"


def _dependencies(path):
    package = ".".join(("xenon", *path.relative_to(ROOT).parent.parts))
    for node in ast.walk(ast.parse(path.read_bytes())):
        if isinstance(node, ast.ImportFrom):
            name = node.module or ""
            if node.level:
                name = resolve_name("." * node.level + name, package)
            yield name
            for alias in node.names:
                yield f"{name}.{alias.name}"
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)


def _under(name, prefix):
    return name == prefix or name.startswith(prefix + ".")


class TestGuiBoundaries(unittest.TestCase):
    def test_theme_does_not_depend_on_application_or_feature_code(self):
        for path in (ROOT / "gui" / "theme").rglob("*.py"):
            for name in _dependencies(path):
                with self.subTest(path=path, dependency=name):
                    self.assertTrue(
                        name.split(".")[0] in sys.stdlib_module_names
                        or _under(name, "PySide6")
                        or _under(name, "xenon.shared.appearance")
                        or _under(name, "xenon.gui.theme"),
                    )

    def test_reusable_gui_and_feature_views_do_not_import_composition(self):
        gui = ROOT / "gui"
        reusable = [gui / "icons.py", gui / "shell" / "navigation.py"]
        for package in ("components", "presentation", "platform", "theme"):
            reusable.extend((gui / package).rglob("*.py"))
        feature_views = [
            path for feature in (ROOT / "features").iterdir()
            for path in (feature / "presentation").rglob("*.py")
        ]
        for path in reusable + feature_views:
            for name in _dependencies(path):
                with self.subTest(path=path, dependency=name):
                    self.assertFalse(
                        _under(name, "xenon.gui.shell.window")
                        or _under(name, "xenon.gui.dashboard")
                        or _under(name, "xenon.application.bootstrap"),
                    )
