"""Shared contracts must stay free of feature, GUI and adapter dependencies."""
import ast
import importlib
from importlib.util import resolve_name
import unittest

from tests._paths import REPOSITORY_ROOT


SHARED_MODULES = (
    "xenon.shared.appearance",
    "xenon.shared.dependencies",
    "xenon.shared.errors",
    "xenon.shared.events.bus",
    "xenon.shared.events.types",
    "xenon.shared.files.validation",
    "xenon.shared.files.identity",
    "xenon.shared.files.destination",
    "xenon.shared.files.media_output",
    "xenon.shared.media.models",
    "xenon.shared.media.serialization",
    "xenon.shared.media.capabilities",
    "xenon.shared.media.compatibility",
    "xenon.shared.tasks.models",
    "xenon.shared.tasks.context",
)


class TestSharedBoundaries(unittest.TestCase):
    def test_shared_modules_import_without_optional_runtime(self):
        for name in SHARED_MODULES:
            with self.subTest(module=name):
                self.assertEqual(importlib.import_module(name).__name__, name)

    def test_shared_modules_do_not_depend_on_other_xenon_layers(self):
        root = REPOSITORY_ROOT / "xenon" / "shared"
        for path in root.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    if node.level:
                        relative = path.relative_to(root).parent.parts
                        package = ".".join(("xenon", "shared", *relative))
                        module = resolve_name("." * node.level + module, package)
                    names = [module]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    with self.subTest(path=path, dependency=name):
                        self.assertFalse(name == "xenon" or
                                         (name.startswith("xenon.") and
                                          not (name == "xenon.shared" or name.startswith("xenon.shared."))))
                        self.assertFalse(name == "PySide6" or name.startswith("PySide6."))
                        self.assertFalse(name == "libtorrent" or name.startswith("libtorrent."))
