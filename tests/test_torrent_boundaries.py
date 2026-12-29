"""Torrent models, validation and persisted snapshots must remain runtime-independent."""

import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


class TestTorrentBoundaries(unittest.TestCase):
    def test_torrent_domain_validation_persistence_and_adapter_dependencies(self):
        root = Path(__file__).resolve().parents[1] / "xenon" / "features" / "torrents"
        namespace = "xenon.features.torrents"
        for layer in ("domain", "validation", "persistence", "adapters"):
            allowed = ("xenon.shared", f"{namespace}.domain")
            if layer in ("validation", "persistence", "adapters"):
                allowed += (f"{namespace}.validation",)
            if layer == "persistence":
                allowed += (f"{namespace}.persistence",)
            if layer == "adapters":
                # The native engine currently reuses persisted transfer validation.
                allowed += (f"{namespace}.persistence", f"{namespace}.adapters",
                            "xenon.infrastructure", "libtorrent")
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
