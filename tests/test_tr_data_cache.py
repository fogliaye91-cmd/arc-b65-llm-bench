#!/usr/bin/env python3
"""Regression and benchmark tests for trData() Map memoization in docs/index.html."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE_TEST_SCRIPT = ROOT / "tests" / "test_tr_data_cache.mjs"


class TestTrDataCache(unittest.TestCase):
    def test_tr_data_cache_equivalence_and_benchmark(self) -> None:
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")

        proc = subprocess.run(
            [node, str(NODE_TEST_SCRIPT)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"Node trData cache test failed (exit {proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("0 mismatches", proc.stdout)


if __name__ == "__main__":
    unittest.main()
