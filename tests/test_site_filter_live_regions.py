#!/usr/bin/env python3
"""Unit and Playwright tests for WCAG 2.2 SC 4.1.3 polite live regions on filter updates."""

from __future__ import annotations

import functools
import http.server
import os
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
INDEX_HTML = DOCS_DIR / "index.html"


class _ElementAttrParser(HTMLParser):
    def __init__(self, target_ids: set[str]) -> None:
        super().__init__()
        self.target_ids = target_ids
        self.elements: dict[str, dict[str, str | None]] = {}
        self.text_by_id: dict[str, str] = {}
        self._active_id: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): v for k, v in attrs}
        el_id = attr_map.get("id")
        if el_id in self.target_ids:
            self.elements[el_id] = attr_map
            self.text_by_id[el_id] = ""
            self._active_id = el_id

    def handle_data(self, data: str) -> None:
        if self._active_id is not None:
            self.text_by_id[self._active_id] += data

    def handle_endtag(self, tag: str) -> None:
        if self._active_id is not None:
            self._active_id = None


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _LocalDocsServer:
    def __init__(self, directory: Path) -> None:
        handler = functools.partial(_QuietHandler, directory=str(directory))
        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/index.html"

    def __enter__(self) -> _LocalDocsServer:
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


class TestFilterLiveRegionMarkup(unittest.TestCase):
    def test_live_region_attributes_in_index_html(self) -> None:
        parser = _ElementAttrParser({"benchFilterStatus", "promptCountSub"})
        parser.feed(INDEX_HTML.read_text(encoding="utf-8"))
        parser.close()

        self.assertIn("benchFilterStatus", parser.elements)
        bench_attrs = parser.elements["benchFilterStatus"]
        classes = (bench_attrs.get("class") or "").split()
        self.assertIn("sr-only", classes)
        self.assertEqual(bench_attrs.get("role"), "status")
        self.assertEqual(bench_attrs.get("aria-live"), "polite")
        self.assertEqual(bench_attrs.get("aria-atomic"), "true")
        self.assertEqual(parser.text_by_id["benchFilterStatus"].strip(), "")

        self.assertIn("promptCountSub", parser.elements)
        prompt_attrs = parser.elements["promptCountSub"]
        self.assertEqual(prompt_attrs.get("role"), "status")
        self.assertEqual(prompt_attrs.get("aria-live"), "polite")
        self.assertEqual(prompt_attrs.get("aria-atomic"), "true")


class TestFilterLiveRegionsPlaywright(unittest.TestCase):
    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def _stub_chart_cdn(self, page) -> None:
        page.route(
            "https://cdn.jsdelivr.net/**",
            lambda route: route.fulfill(
                status=200,
                content_type="application/javascript",
                body="window.Chart = class { constructor() {} destroy() {} };",
            ),
        )

    def test_benchmark_filter_live_region_bilingual_and_initial_silence(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                self._stub_chart_cdn(page)

                page.goto(srv.url, wait_until="networkidle")
                self.assertEqual(page_errors, [])

                status = page.locator("#benchFilterStatus")
                self.assertEqual(status.get_attribute("role"), "status")
                self.assertEqual(status.get_attribute("aria-live"), "polite")
                self.assertEqual(status.get_attribute("aria-atomic"), "true")

                # Silent on initial page load
                self.assertEqual(status.text_content(), "")
                self.assertGreater(int(page.locator("#kpiCount").inner_text().strip()), 0)

                # Switching language before any filter stays silent
                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertEqual(status.text_content(), "")
                page.locator('.lang-btn[data-lang="zh"]').click()
                self.assertEqual(status.text_content(), "")

                # GPU filter announces localized count without moving focus
                gpu1_btn = page.locator('#gpuFilter .seg-btn[data-gpu="1"]')
                gpu1_btn.click()
                single_count = page.locator("#kpiCount").inner_text().strip()
                self.assertIn(f"共匹配 {single_count} 条测试记录", status.text_content() or "")
                self.assertEqual(page.evaluate("document.activeElement?.dataset?.gpu"), "1")

                # Reset GPU filter and toggle latestOnly
                page.locator('#gpuFilter .seg-btn[data-gpu="all"]').click()
                page.locator("#latestOnly").check()
                latest_count = page.locator("#kpiCount").inner_text().strip()
                self.assertIn(f"共匹配 {latest_count} 条测试记录", status.text_content() or "")
                page.locator("#latestOnly").uncheck()

                # Debounced search yielding zero rows announces zh empty-state message
                search = page.locator("#searchInput")
                search.fill("definitely-no-such-benchmark-xyz")
                page.wait_for_function(
                    "() => document.getElementById('benchFilterStatus').textContent === '没有匹配的测试记录'",
                    timeout=3000,
                )
                self.assertEqual(page.evaluate("document.activeElement?.id"), "searchInput")
                self.assertEqual(page.locator("#tableBody [role='status'], #tableBody [aria-live]").count(), 0)

                # Language switch updates empty-state live region to English
                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertEqual(status.text_content(), "No matching records")

                # Clearing search announces English count after debounce
                search.fill("")
                page.wait_for_function(
                    "() => (document.getElementById('benchFilterStatus').textContent || '').startsWith('Showing ')",
                    timeout=3000,
                )
                total_count = page.locator("#kpiCount").inner_text().strip()
                self.assertIn(f"Showing {total_count} matching records", status.text_content() or "")

                # Switching back to Chinese updates count announcement to Chinese
                page.locator('.lang-btn[data-lang="zh"]').click()
                self.assertIn(f"共匹配 {total_count} 条测试记录", status.text_content() or "")
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_prompt_filter_live_region_bilingual_and_no_duplicates(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                self._stub_chart_cdn(page)

                page.goto(srv.url, wait_until="networkidle")
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)

                count_sub = page.locator("#promptCountSub")
                self.assertEqual(count_sub.get_attribute("role"), "status")
                self.assertEqual(count_sub.get_attribute("aria-live"), "polite")
                self.assertEqual(count_sub.get_attribute("aria-atomic"), "true")
                self.assertIn("当前 102 / 102 条", count_sub.text_content() or "")

                # Difficulty filter updates polite status region
                page.locator('#diffFilter .seg-btn[data-diff="困难"]').click()
                hard_count = page.locator(".prompt-item").count()
                self.assertIn(f"当前 {hard_count} / 102 条", count_sub.text_content() or "")
                self.assertNotIn("没有匹配的提示词", count_sub.text_content() or "")

                # Search empty state announces noPrompts in #promptCountSub without duplicate live nodes in #promptList
                prompt_search = page.locator("#promptSearch")
                prompt_search.fill("definitely-no-such-prompt-xyz")
                page.wait_for_function(
                    "() => (document.getElementById('promptCountSub').textContent || '').includes('没有匹配的提示词')",
                    timeout=3000,
                )
                self.assertIn("当前 0 / 102 条", count_sub.text_content() or "")
                self.assertEqual(page.evaluate("document.activeElement?.id"), "promptSearch")
                self.assertEqual(page.locator("#promptList [role='status'], #promptList [aria-live]").count(), 0)

                # Switch language to English -> empty state updates to English
                page.locator('.lang-btn[data-lang="en"]').click()
                en_empty = count_sub.text_content() or ""
                self.assertIn("Showing 0 / 102", en_empty)
                self.assertIn("No matching prompts", en_empty)

                # Clear search -> English filtered count without empty notice
                prompt_search.fill("")
                en_filtered = count_sub.text_content() or ""
                self.assertIn(f"Showing {hard_count} / 102", en_filtered)
                self.assertNotIn("No matching prompts", en_filtered)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_prompt_error_alert_role_preserved(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                self._stub_chart_cdn(page)
                page.route("**/assets/prompts.js", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator("#retryPromptsBtn").wait_for(state="visible", timeout=5000)

                self.assertEqual(page.locator('#promptList [role="alert"]').count(), 1)
                self.assertEqual(page.locator('#promptDetail [role="alert"]').count(), 1)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
