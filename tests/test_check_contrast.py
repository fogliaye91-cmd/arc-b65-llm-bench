"""Unit tests for harness/check_contrast.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))

import check_contrast as cc  # noqa: E402


class TestCheckContrast(unittest.TestCase):
    def setUp(self) -> None:
        self.html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        self.root_vars = cc.parse_root_vars(self.html)
        self.palettes = cc.parse_palettes(self.html)

    def test_dashboard_passes_all_contrast_checks(self) -> None:
        self.assertEqual(cc.run(ROOT / "docs" / "index.html"), 0)

    def test_root_sync_detects_missing_or_mismatched_control_border(self) -> None:
        missing_root = dict(self.root_vars)
        missing_root.pop("--control-border", None)
        errors = cc.check_root_sync(missing_root, self.palettes)
        self.assertTrue(any("--control-border" in err for err in errors))

        mismatched_root = dict(self.root_vars)
        mismatched_root["--control-border"] = "#000000"
        errors = cc.check_root_sync(mismatched_root, self.palettes)
        self.assertTrue(any("--control-border" in err for err in errors))

    def test_missing_control_border_key_fails(self) -> None:
        palette = dict(self.palettes[0])
        palette.pop("controlBorder", None)
        failures, _, _ = cc.check_palette(palette)
        self.assertTrue(any("controlBorder" in f for f in failures))

    def test_low_contrast_control_border_fails(self) -> None:
        palette = dict(self.palettes[0])
        # Same as decorative --border (#DDD2BF), below 3:1 against bgSurface/bgSubtle
        palette["controlBorder"] = palette["border"]
        failures, _, _ = cc.check_palette(palette)
        self.assertTrue(any("controlBorder on bgSurface" in f for f in failures))
        self.assertTrue(any("controlBorder on bgSubtle" in f for f in failures))

    def test_low_contrast_placeholder_fails(self) -> None:
        palette = dict(self.palettes[0])
        # Very faint muted text (< 4.5:1 on bgSurface)
        palette["textMuted"] = "#A89E92"
        failures, _, _ = cc.check_palette(palette)
        self.assertTrue(any("placeholder (textMuted) on bgSurface" in f for f in failures))

    def test_invalid_color_scheme_fails(self) -> None:
        palette = dict(self.palettes[0])
        palette["colorScheme"] = "sepia"
        failures, _, _ = cc.check_palette(palette)
        self.assertTrue(any("colorScheme" in f for f in failures))


if __name__ == "__main__":
    unittest.main()
