#!/usr/bin/env python3
"""Unit and Playwright tests for deferred scripts, lazy-loaded prompts, and Chart.js fallback guards."""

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


class _HeadScriptParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_head = False
        self.head_scripts: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "head":
            self.in_head = True
        elif tag_lower == "script" and self.in_head:
            self.head_scripts.append({k.lower(): v for k, v in attrs})

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "head":
            self.in_head = False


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


class TestHeadScriptMarkup(unittest.TestCase):
    def test_head_has_zero_blocking_scripts_and_no_prompts_js(self) -> None:
        parser = _HeadScriptParser()
        parser.feed(INDEX_HTML.read_text(encoding="utf-8"))
        parser.close()

        self.assertGreaterEqual(len(parser.head_scripts), 2)
        srcs = [(s.get("src") or "").strip() for s in parser.head_scripts]

        for script in parser.head_scripts:
            self.assertTrue(
                "defer" in script or "async" in script,
                f"Blocking <script> found in <head>: {script}",
            )

        self.assertFalse(
            any("prompts.js" in src for src in srcs),
            f"assets/prompts.js must not be loaded in <head>: {srcs}",
        )

        chart_scripts = [s for s in parser.head_scripts if "chart.js@4.4.4" in (s.get("src") or "")]
        self.assertEqual(len(chart_scripts), 1)
        self.assertIn("defer", chart_scripts[0])
        self.assertTrue((chart_scripts[0].get("integrity") or "").startswith("sha384-"))
        self.assertEqual((chart_scripts[0].get("crossorigin") or "").lower(), "anonymous")

        data_scripts = [s for s in parser.head_scripts if (s.get("src") or "").strip() == "assets/data.js"]
        self.assertEqual(len(data_scripts), 1)
        self.assertIn("defer", data_scripts[0])


class TestDashboardLazyLoadingAndFallback(unittest.TestCase):
    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def test_lazy_prompts_and_normal_boot_over_http(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                prompt_requests: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "request",
                    lambda req: prompt_requests.append(req.url) if "assets/prompts.js" in req.url else None,
                )

                # Stub Chart.js CDN so normal chart path is deterministic offline
                page.route(
                    "https://cdn.jsdelivr.net/**",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/javascript",
                        body="window.Chart = class { constructor() {} destroy() {} };",
                    ),
                )

                page.goto(srv.url, wait_until="networkidle")

                self.assertEqual(page_errors, [])
                self.assertEqual(prompt_requests, [], "assets/prompts.js should not load on initial page load")
                self.assertEqual(page.locator(".prompt-item").count(), 0)
                self.assertGreater(page.locator("#tableBody tr").count(), 0)
                self.assertNotEqual(page.locator("#kpiMaxDecode").inner_text().strip(), "—")

                # Language switching before opening prompts tab must not fail or load prompts
                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertEqual(page_errors, [])
                self.assertEqual(prompt_requests, [])
                self.assertEqual(page.locator(".prompt-item").count(), 0)
                page.locator('.lang-btn[data-lang="zh"]').click()

                # Activate prompts tab -> loads assets/prompts.js once and renders 102 prompts
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)

                self.assertEqual(len(prompt_requests), 1)
                self.assertEqual(page.locator(".prompt-item").count(), 102)
                self.assertTrue(page.locator("#promptDetail h3").inner_text().strip())

                # Search & difficulty filter still work
                page.locator('#diffFilter .seg-btn[data-diff="困难"]').click()
                hard_count = page.locator(".prompt-item").count()
                self.assertGreater(hard_count, 0)
                self.assertLess(hard_count, 102)

                page.locator('#diffFilter .seg-btn[data-diff="all"]').click()
                self.assertEqual(page.locator(".prompt-item").count(), 102)

                # Keyboard navigation works inside #promptList
                first_title = page.locator("#promptDetail h3").inner_text()
                page.locator('.prompt-item[tabindex="0"]').focus()
                page.keyboard.press("ArrowDown")
                second_title = page.locator("#promptDetail h3").inner_text()
                self.assertNotEqual(first_title, second_title)

                # Switching away and back does not reload assets/prompts.js
                page.locator('.page-tab[data-page="bench"]').click()
                page.locator('.page-tab[data-page="prompts"]').click()
                self.assertEqual(len(prompt_requests), 1)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_offline_cdn_fallback_guards_and_localization(self) -> None:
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

                # Simulate cdn.jsdelivr.net outage
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")

                self.assertEqual(page_errors, [], f"Uncaught errors when CDN is blocked: {page_errors}")
                self.assertNotEqual(page.locator("#kpiMaxDecode").inner_text().strip(), "—")
                self.assertGreater(page.locator("#tableBody tr").count(), 0)

                # Both bar chart container and trend chart panel show Chinese fallback notices
                bar_fallback_zh = page.locator("#modelCharts .chart-fallback").inner_text()
                trend_fallback_zh = page.locator(".chart-box .chart-fallback").inner_text()
                self.assertIn("Chart.js", bar_fallback_zh)
                self.assertIn("Chart.js", trend_fallback_zh)

                # Table sorting still works while CDN is blocked
                page.locator('thead th[data-sort="decode_tps"] .sort-btn').click()
                self.assertEqual(
                    page.locator('thead th[data-sort="decode_tps"]').get_attribute("aria-sort"),
                    "descending",
                )

                # Language switch updates fallback notices to English without errors
                page.locator('.lang-btn[data-lang="en"]').click()
                bar_fallback_en = page.locator("#modelCharts .chart-fallback").inner_text()
                trend_fallback_en = page.locator(".chart-box .chart-fallback").inner_text()
                self.assertIn("Chart library unavailable", bar_fallback_en)
                self.assertIn("Chart library unavailable", trend_fallback_en)

                # Lazy-loaded prompts still work while CDN is blocked
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)
                self.assertEqual(page.locator(".prompt-item").count(), 102)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_prompts_load_error_and_retry(self) -> None:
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
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                attempts = {"count": 0}

                def _flaky_prompts(route):
                    attempts["count"] += 1
                    if attempts["count"] == 1:
                        route.abort("failed")
                    else:
                        route.continue_()

                page.route("**/assets/prompts.js", _flaky_prompts)

                page.goto(srv.url, wait_until="networkidle")
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator("#retryPromptsBtn").wait_for(state="visible", timeout=5000)
                self.assertEqual(page.locator(".prompt-item").count(), 0)

                page.locator("#retryPromptsBtn").click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)
                self.assertEqual(page.locator(".prompt-item").count(), 102)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_file_protocol_lazy_loads_prompts_without_cors(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(INDEX_HTML.as_uri(), wait_until="load")
                self.assertEqual(page_errors, [])
                self.assertEqual(page.locator(".prompt-item").count(), 0)
                self.assertGreater(page.locator("#tableBody tr").count(), 0)

                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)
                self.assertEqual(page.locator(".prompt-item").count(), 102)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()

    def test_prompt_roving_tabindex_keyboard_search_sync_and_status_announcer(self) -> None:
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
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")

                # Dedicated polite status announcer exists with sr-only & ARIA22 attributes,
                # and stays silent on initial boot and language-only switch.
                announcer = page.locator("#filterStatusAnnouncer")
                self.assertEqual(announcer.get_attribute("role"), "status")
                self.assertEqual(announcer.get_attribute("aria-live"), "polite")
                self.assertEqual(announcer.get_attribute("aria-atomic"), "true")
                self.assertIn("sr-only", (announcer.get_attribute("class") or "").split())
                self.assertEqual(announcer.inner_text().strip(), "")

                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertEqual(announcer.inner_text().strip(), "")
                page.locator('.lang-btn[data-lang="zh"]').click()
                self.assertEqual(announcer.inner_text().strip(), "")

                # Benchmarks tab filters announce localized counts without stealing focus
                gpu2_btn = page.locator('#gpuFilter .seg-btn[data-gpu="2"]')
                gpu2_btn.click()
                self.assertIn("条基准记录", announcer.inner_text())
                self.assertTrue(
                    page.evaluate("document.activeElement === document.querySelector('#gpuFilter .seg-btn[data-gpu=\"2\"]')")
                )

                model_select = page.locator("#modelFilter")
                second_model = model_select.locator("option").nth(1).get_attribute("value")
                model_select.focus()
                model_select.select_option(second_model)
                self.assertIn("基准记录", announcer.inner_text())
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "modelFilter")

                engine_select = page.locator("#engineFilter")
                second_engine = engine_select.locator("option").nth(1).get_attribute("value")
                engine_select.focus()
                engine_select.select_option(second_engine)
                self.assertIn("基准记录", announcer.inner_text())
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "engineFilter")

                latest_only = page.locator("#latestOnly")
                latest_only.focus()
                latest_only.click()
                self.assertIn("基准记录", announcer.inner_text())
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "latestOnly")

                # Reset filters and verify search input announces in English
                page.locator('.lang-btn[data-lang="en"]').click()
                search_input = page.locator("#searchInput")
                search_input.focus()
                search_input.fill("nonexistent-benchmark-query-xyz")
                page.wait_for_timeout(250)
                self.assertIn("No matching benchmark records", announcer.inner_text())
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "searchInput")

                # Switch back to Chinese and open Prompts tab
                page.locator('.lang-btn[data-lang="zh"]').click()
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)

                # Footer hint documents Home and End alongside arrows
                self.assertIn("Home", page.locator('#page-prompts .footer-note').inner_text())
                self.assertIn("End", page.locator('#page-prompts .footer-note').inner_text())

                # Roving tabindex: exactly 1 item has tabindex="0", 101 items have tabindex="-1"
                self.assertEqual(page.locator('#promptList .prompt-item[tabindex="0"]').count(), 1)
                self.assertEqual(page.locator('#promptList .prompt-item[tabindex="-1"]').count(), 101)
                self.assertEqual(
                    page.locator('#promptList .prompt-item[tabindex="0"]').get_attribute("aria-current"),
                    "true",
                )

                # Tabbing from #promptSearch to #copyPromptBtn takes exactly 3 Tab presses
                page.locator("#promptSearch").focus()
                page.keyboard.press("Tab")
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "exportPromptsBtn")
                page.keyboard.press("Tab")
                self.assertTrue(
                    page.evaluate(
                        "document.activeElement && document.activeElement.classList.contains('prompt-item') && document.activeElement.tabIndex === 0"
                    )
                )
                page.keyboard.press("Tab")
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "copyPromptBtn")

                # Arrow navigation steps from the focused item rather than stale pState.current
                first_no = page.locator("#promptList .prompt-item").first.get_attribute("data-no")
                last_no = page.locator("#promptList .prompt-item").last.get_attribute("data-no")
                third_no = page.locator("#promptList .prompt-item").nth(2).get_attribute("data-no")
                fourth_no = page.locator("#promptList .prompt-item").nth(3).get_attribute("data-no")

                page.locator(f'#promptList .prompt-item[data-no="{third_no}"]').focus()
                page.keyboard.press("ArrowDown")
                self.assertEqual(
                    page.evaluate("document.activeElement && document.activeElement.dataset.no"),
                    fourth_no,
                )
                self.assertTrue(page.locator("#promptDetail h3").inner_text().startswith(f"{fourth_no} ·"))
                self.assertEqual(page.locator('#promptList .prompt-item[tabindex="0"]').count(), 1)

                # Home, ArrowUp wrap to last, ArrowDown wrap to first, End
                page.keyboard.press("Home")
                self.assertEqual(
                    page.evaluate("document.activeElement && document.activeElement.dataset.no"),
                    first_no,
                )
                self.assertTrue(page.locator("#promptDetail h3").inner_text().startswith(f"{first_no} ·"))

                page.keyboard.press("ArrowUp")
                self.assertEqual(
                    page.evaluate("document.activeElement && document.activeElement.dataset.no"),
                    last_no,
                )
                self.assertTrue(page.locator("#promptDetail h3").inner_text().startswith(f"{last_no} ·"))

                page.keyboard.press("ArrowDown")
                self.assertEqual(
                    page.evaluate("document.activeElement && document.activeElement.dataset.no"),
                    first_no,
                )

                page.keyboard.press("End")
                self.assertEqual(
                    page.evaluate("document.activeElement && document.activeElement.dataset.no"),
                    last_no,
                )
                self.assertTrue(page.locator("#promptDetail h3").inner_text().startswith(f"{last_no} ·"))

                # #promptSearch syncs #promptDetail without copying and announces count
                prompt_search = page.locator("#promptSearch")
                prompt_search.focus()
                prompt_search.fill("99")
                page.wait_for_timeout(250)
                self.assertTrue(page.locator("#promptDetail h3").inner_text().startswith("99 ·"))
                self.assertNotIn("show", (page.locator("#promptToast").get_attribute("class") or "").split())
                self.assertIn("条提示词", announcer.inner_text())
                self.assertEqual(page.evaluate("document.activeElement && document.activeElement.id"), "promptSearch")

                # Non-matching search shows localized empty state in #promptDetail instead of stale content
                prompt_search.fill("zzzz-no-such-prompt-9999")
                page.wait_for_timeout(250)
                self.assertEqual(page.locator("#promptList .prompt-item").count(), 0)
                self.assertEqual(page.locator("#promptDetail h3").count(), 0)
                self.assertIn("没有匹配的提示词", page.locator("#promptDetail").inner_text())
                self.assertIn("没有匹配的提示词", announcer.inner_text())

                # Switching language re-localizes the empty state in #promptDetail
                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertIn("No matching prompts", page.locator("#promptDetail").inner_text())
                self.assertIn("Home", page.locator('#page-prompts .footer-note').inner_text())

                # Clearing search restores list, active selection, and English live-region count
                prompt_search.fill("")
                self.assertEqual(page.locator("#promptList .prompt-item").count(), 102)
                self.assertTrue(page.locator("#promptDetail h3").inner_text().strip())
                self.assertIn("Showing 102 of 102 prompts", announcer.inner_text())

                # #diffFilter announces localized count without stealing focus
                hard_btn = page.locator('#diffFilter .seg-btn[data-diff="困难"]')
                hard_btn.click()
                hard_count = page.locator("#promptList .prompt-item").count()
                self.assertIn(f"Showing {hard_count} of 102 prompts", announcer.inner_text())
                self.assertEqual(page.locator('#promptList .prompt-item[tabindex="0"]').count(), 1)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
