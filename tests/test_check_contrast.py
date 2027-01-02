#!/usr/bin/env python3
"""Unit tests for harness/check_contrast.py."""

from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))

import check_contrast  # noqa: E402


class TestCheckContrast(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")

    def _run_on_html(self, html: str) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "index.html"
            target.write_text(html, encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                rc = check_contrast.run(target)
            return rc, stdout.getvalue(), stderr.getvalue()

    def test_current_dashboard_passes(self) -> None:
        rc, stdout, stderr = self._run_on_html(self.html)
        self.assertEqual(rc, 0, msg=f"Unexpected failure:\n{stderr}")
        self.assertIn("Contrast check PASSED", stdout)
        self.assertIn("::placeholder CSS check: OK", stdout)

    def test_fails_when_control_border_below_threshold(self) -> None:
        mutated = self.html.replace("--control-border: #877968;", "--control-border: #DDD2BF;")
        mutated = mutated.replace('controlBorder: "#877968"', 'controlBorder: "#DDD2BF"')
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn("controlBorder on bgSurface", stderr)
        self.assertIn("controlBorder on bgSubtle", stderr)

    def test_fails_when_root_control_border_drifts(self) -> None:
        mutated = self.html.replace("--control-border: #877968;", "--control-border: #6E8296;")
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn(":root --control-border", stderr)

    def test_fails_when_root_color_scheme_drifts(self) -> None:
        mutated = self.html.replace("color-scheme: light;", "color-scheme: dark;", 1)
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn(":root color-scheme", stderr)

    def test_fails_when_placeholder_rule_removed(self) -> None:
        mutated = re.sub(r"input::placeholder\s*\{[^}]*\}", "", self.html, flags=re.DOTALL)
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn("Missing `::placeholder` CSS rule", stderr)

    def test_fails_when_placeholder_missing_opacity(self) -> None:
        mutated = re.sub(
            r"(input::placeholder\s*\{[^}]*?)opacity\s*:\s*1\s*;",
            r"\1",
            self.html,
            flags=re.DOTALL,
        )
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn("opacity: 1", stderr)

    def test_fails_when_control_border_key_missing(self) -> None:
        mutated = self.html.replace('controlBorder: "#6282A3",', "")
        rc, _stdout, stderr = self._run_on_html(mutated)
        self.assertEqual(rc, 1)
        self.assertIn("missing required key(s): controlBorder", stderr)


if __name__ == "__main__":
    unittest.main()
