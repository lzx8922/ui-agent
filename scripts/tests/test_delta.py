# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Delta protocol checks with isolated cache and no desktop input."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from uiagent import cli, delta, screen
from uiagent.uia import Node
with patch.object(screen, "load_config", return_value={"screen": "off"}):
    import mcp_server as mcp


def nodes():
    return [Node(i, 1, (i,), "Edit", 50004, "private title", str(i),
                 "test", "private value", (0, 0, 20, 20)) for i in range(8)]


class DeltaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, UIAGENT_CONFIG=str(self.root/"config.json"))
        env.start()
        self.addCleanup(env.stop)
        self.folder = self.root/"tree-cache-v1"
        self.win = {"hwnd": 42, "pid": 7, "title": "private window"}
        self.tree = nodes()
        self.args = {"hwnd": 42, "since": "start"}
        self.cursor = self.read().split()[1]
        self.args["since"] = self.cursor

    def read(self, **kw):
        return delta.render(self.win, self.tree, dict(self.args, **kw), "header")[1]

    def test_default(self):
        a, b = delta.render(self.win, self.tree, {}, "header")
        self.assertEqual(a, b)
        self.assertNotIn("FULL", b)

    def test_same(self):
        self.assertEqual(self.read(), "SAME " + self.cursor)

    def test_sparse(self):
        self.tree[3].value = "changed"
        out = self.read()
        self.assertTrue(out.startswith("DELTA "))
        self.assertIn("changed", out)
        self.assertNotIn("#4", out)
        self.assertEqual(self.read(), out)
        self.assertTrue(self.read(since=out.split()[1]).startswith("SAME "))

    def test_removed(self):
        self.tree.pop()
        self.assertIn("-#7", self.read())

    def test_added(self):
        self.tree.append(Node(8, 1, (8,), "Text", 50020, "done", "", "", "", None))
        self.assertIn("#8 Text", self.read())

    def test_dense(self):
        for n in self.tree:
            n.value = "changed"
        self.assertTrue(self.read().startswith("FULL "))

    def test_cache_content(self):
        data = next(self.folder.iterdir()).read_bytes()
        self.assertNotIn(b"private", data)
        self.assertNotIn(b"Edit", data)

    def test_scope(self):
        for kw in (dict(raw=True), dict(rect=True), dict(depth=5)):
            self.assertTrue(self.read(**kw).startswith("FULL "))
        self.win["pid"] += 1
        self.assertTrue(self.read().startswith("FULL "))

    def test_invalid(self):
        for kw in (dict(hwnd=None), dict(since="../file"), dict(json=True),
                   dict(save="x"), dict(markdown=True), dict(since="")):
            with self.assertRaises(ValueError):
                self.read(**kw)

    def test_clock_resolution(self):
        # NTFS timestamps can lead the Windows Python clock slightly.
        stamp = next(self.folder.iterdir()).stat().st_mtime
        with patch.object(delta.time, "time", return_value=stamp - 0.015):
            self.assertEqual(self.read(), "SAME " + self.cursor)

    def test_expiry(self):
        p = next(self.folder.iterdir())
        os.utime(p, (1, 1))
        self.assertTrue(self.read().startswith("FULL "))

    def test_corrupt(self):
        next(self.folder.iterdir()).write_bytes(b"broken")
        self.assertTrue(self.read().startswith("FULL "))

    def test_cache_error(self):
        with patch.object(delta, "_save", side_effect=OSError):
            self.assertIn("NO_CACHE no-cursor", self.read())

    def test_no_incomplete_baseline(self):
        self.tree[0].truncated = True
        self.assertIn("INCOMPLETE no-cursor", self.read())
        self.tree.clear()
        self.assertIn("INCOMPLETE no-cursor", self.read())

    def test_bound(self):
        with patch.object(delta, "LIMIT", 3):
            for i in range(9):
                self.tree[1].name = str(i)
                self.read()
        self.assertEqual(len(list(self.folder.glob("*.json"))), 3)

    def test_other_process(self):
        code = ("from test_delta import *\n"
                "print(delta.render(%r, nodes(), %r, 'header')[1])" % (self.win, self.args))
        result = subprocess.check_output([sys.executable, "-B", "-c", code], cwd=ROOT/"tests")
        self.assertEqual(result.decode().strip(), "SAME "+self.cursor)

    def test_mcp(self):
        with patch.object(mcp, "SAFE", True), patch.object(mcp, "_target",
                          return_value=(self.win, self.tree)):
            full = mcp.t_tree(dict(hwnd=42))
            out = mcp.t_tree(dict(hwnd=42, since="start"))
            self.assertEqual(out.split("\n", 1)[1], full)
            self.assertTrue(mcp.t_tree(dict(hwnd=42, since=out.split()[1])).startswith("SAME "))
            schema = next(t for t in mcp.advertised_tools() if t["name"] == "ui_tree")
            self.assertIn("since", schema["inputSchema"]["properties"])

    def test_rebuild_after_reorder(self):
        def rows(text):
            return {int(l.split("#", 1)[1].split()[0]): l for l in text.splitlines()
                    if l.lstrip().startswith("#")}
        baseline = rows(self.read(since="start"))
        self.tree[0], self.tree[1] = self.tree[1], self.tree[0]
        self.tree.pop()
        for i, node in enumerate(self.tree):
            node.idx, node.path = i, (i,)
        out = self.read()
        self.assertTrue(out.startswith("DELTA "))
        for line in out.splitlines():
            if line.startswith("-#"):
                del baseline[int(line[2:])]
        baseline.update(rows(out))
        self.assertEqual(baseline, rows(self.read(since="start")))

    def test_stats_unavailable(self):
        with patch.dict(sys.modules, {"tiktoken": None}), self.assertRaises(ValueError):
            delta.stats("old", "new")

    def test_cli(self):
        ns = cli.build_parser().parse_args(["tree", "--hwnd", "42", "--since", "start"])
        with patch.object(cli.ops, "resolve", return_value=self.win), \
                patch.object(cli.ops, "observe", return_value=self.tree), \
                patch.object(cli, "UIA"), patch.object(cli.O, "target"), \
                patch("builtins.print") as out:
            cli.cmd_tree(ns)
            self.assertTrue(out.call_args.args[0].startswith("FULL "))


if __name__ == "__main__":
    unittest.main()
