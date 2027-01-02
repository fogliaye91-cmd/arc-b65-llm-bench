#!/usr/bin/env python3
"""Playwright regression tests for WCAG 2.2 SC 1.4.10 Reflow at 320x640."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

TESTS_DIR = str(Path(__file__).resolve().parent)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from test_site_loading_and_fallback import DOCS_DIR, _LocalDocsServer

# Deterministic offline Chart.js stub that mimics responsive canvas sizing
# (explicit width/height attributes + inline CSS dimensions updated on resize).
_RESPONSIVE_CHART_STUB = """
window.Chart = class {
  constructor(target, config) {
    this.canvas = target && target.canvas ? target.canvas : target;
    this.config = config || {};
    this._syncSize = () => {
      if (!this.canvas || !this.canvas.parentElement) return;
      const w = Math.max(1, Math.floor(this.canvas.parentElement.clientWidth));
      const h = Math.max(1, Math.floor(this.canvas.parentElement.clientHeight || 200));
      this.canvas.width = w;
      this.canvas.height = h;
      this.canvas.style.display = "block";
      this.canvas.style.boxSizing = "border-box";
      this.canvas.style.width = w + "px";
      this.canvas.style.height = h + "px";
    };
    this._syncSize();
    if (typeof ResizeObserver !== "undefined" && this.canvas && this.canvas.parentElement) {
      this._ro = new ResizeObserver(() => this._syncSize());
      this._ro.observe(this.canvas.parentElement);
    }
  }
  destroy() {
    if (this._ro) {
      this._ro.disconnect();
      this._ro = null;
    }
  }
};
"""


class TestDashboardReflow(unittest.TestCase):
    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def _assert_no_horizontal_overflow(self, page, context: str) -> None:
        metrics = page.evaluate(
            """() => ({
                innerWidth: window.innerWidth,
                scrollWidth: document.documentElement.scrollWidth,
            })"""
        )
        self.assertLessEqual(
            metrics["scrollWidth"],
            metrics["innerWidth"],
            f"Horizontal overflow in {context}: scrollWidth={metrics['scrollWidth']} > innerWidth={metrics['innerWidth']}",
        )

    def _assert_content_visible(self, page) -> None:
        self.assertGreater(page.locator("#modelCharts .model-chart-card").count(), 0)
        self.assertGreater(page.locator("#modelCharts canvas").count(), 0)
        self.assertTrue(page.locator("#lineChart").is_visible())
        self.assertGreater(page.locator(".chart-a11y-details").count(), 0)
        self.assertTrue(page.locator(".chart-a11y-details").first.is_visible())
        self.assertGreater(page.locator("#tableBody tr").count(), 0)
        self.assertTrue(page.locator("#tableBody tr").first.is_visible())

    def test_fresh_320x640_load_reflow_zh_and_en(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 320, "height": 640})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.add_init_script(_RESPONSIVE_CHART_STUB)
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                page.wait_for_timeout(200)
                self.assertEqual(page_errors, [])
                self._assert_no_horizontal_overflow(page, "fresh 320x640 (zh)")
                self._assert_content_visible(page)

                page.locator('.lang-btn[data-lang="en"]').click()
                page.wait_for_timeout(200)
                self.assertEqual(page_errors, [])
                self._assert_no_horizontal_overflow(page, "fresh 320x640 (en)")
                self._assert_content_visible(page)
            finally:
                browser.close()

    def test_resize_1280_to_320_and_back_reflow_zh_and_en(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.add_init_script(_RESPONSIVE_CHART_STUB)
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                page.wait_for_timeout(200)
                self._assert_no_horizontal_overflow(page, "desktop 1280x900 (zh)")
                desktop_line_w = page.locator("#lineChart").bounding_box()["width"]
                self.assertGreater(desktop_line_w, 400)

                # Shrink to 320x640 (400% zoom equivalent)
                page.set_viewport_size({"width": 320, "height": 640})
                page.wait_for_timeout(300)
                self._assert_no_horizontal_overflow(page, "resized 1280->320 (zh)")
                self._assert_content_visible(page)
                narrow_line_w = page.locator("#lineChart").bounding_box()["width"]
                self.assertLessEqual(narrow_line_w, 320)
                self.assertLess(narrow_line_w, desktop_line_w)

                # Switch language at 320x640
                page.locator('.lang-btn[data-lang="en"]').click()
                page.wait_for_timeout(200)
                self._assert_no_horizontal_overflow(page, "resized 1280->320 (en)")
                self._assert_content_visible(page)

                # Expand back to 1280x900
                page.set_viewport_size({"width": 1280, "height": 900})
                page.wait_for_timeout(300)
                self._assert_no_horizontal_overflow(page, "expanded 320->1280 (en)")
                expanded_line_w = page.locator("#lineChart").bounding_box()["width"]
                self.assertGreater(expanded_line_w, narrow_line_w)
                self.assertGreater(expanded_line_w, 400)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_cdn_blocked_fallback_reflow_at_320x640(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 320, "height": 640})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                page.wait_for_timeout(200)
                self.assertEqual(page_errors, [])
                self._assert_no_horizontal_overflow(page, "cdn-blocked 320x640 (zh)")
                self.assertTrue(page.locator("#modelCharts .chart-fallback").is_visible())
                self.assertTrue(page.locator(".chart-box .chart-fallback").is_visible())
                self.assertGreater(page.locator("#tableBody tr").count(), 0)

                page.locator('.lang-btn[data-lang="en"]').click()
                page.wait_for_timeout(200)
                self.assertEqual(page_errors, [])
                self._assert_no_horizontal_overflow(page, "cdn-blocked 320x640 (en)")
                self.assertTrue(page.locator("#modelCharts .chart-fallback").is_visible())
                self.assertTrue(page.locator(".chart-box .chart-fallback").is_visible())
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
