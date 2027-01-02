#!/usr/bin/env python3
"""Unit and Playwright tests for deferred scripts, lazy-loaded prompts, and Chart.js fallback guards."""

from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import os
import re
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
        self.assertIn("async", chart_scripts[0])
        self.assertNotIn("defer", chart_scripts[0])
        self.assertEqual((chart_scripts[0].get("id") or "").strip(), "chartjsScript")
        self.assertTrue((chart_scripts[0].get("integrity") or "").startswith("sha384-"))
        self.assertEqual((chart_scripts[0].get("crossorigin") or "").lower(), "anonymous")

        data_scripts = [s for s in parser.head_scripts if (s.get("src") or "").strip() == "assets/data.js"]
        self.assertEqual(len(data_scripts), 1)
        self.assertIn("defer", data_scripts[0])
        self.assertLess(
            parser.head_scripts.index(data_scripts[0]),
            parser.head_scripts.index(chart_scripts[0]),
            "assets/data.js must appear before Chart.js in <head>",
        )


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

                # Keyboard navigation works
                first_title = page.locator("#promptDetail h3").inner_text()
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

    def test_cdn_stall_boots_immediately_and_hydrates_charts_on_load(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        stub_chart_js = (
            "window.__chartHydrationCalls = [];\n"
            "window.Chart = class {\n"
            "  constructor(target, cfg) {\n"
            "    window.__chartHydrationCalls.push(cfg && cfg.type ? cfg.type : 'unknown');\n"
            "  }\n"
            "  destroy() {}\n"
            "};\n"
        )
        stub_sri = "sha384-" + base64.b64encode(
            hashlib.sha384(stub_chart_js.encode("utf-8")).digest()
        ).decode("ascii")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                # Rewrite only the SRI hash on the served HTML so the offline stub passes Chromium SRI
                def _serve_index_with_stub_sri(route):
                    html = INDEX_HTML.read_text(encoding="utf-8")
                    patched, count = re.subn(
                        r'integrity="sha384-[^"]+"',
                        f'integrity="{stub_sri}"',
                        html,
                        count=1,
                    )
                    self.assertEqual(count, 1)
                    route.fulfill(
                        status=200,
                        content_type="text/html; charset=utf-8",
                        body=patched,
                    )

                held_cdn_routes = []
                page.route("**/index.html", _serve_index_with_stub_sri)
                page.route("https://cdn.jsdelivr.net/**", lambda route: held_cdn_routes.append(route))

                # Navigate with domcontentloaded: must complete while CDN request is still stalled
                page.goto(srv.url, wait_until="domcontentloaded", timeout=5000)

                self.assertEqual(page_errors, [])
                self.assertEqual(len(held_cdn_routes), 1, "CDN request should still be pending")
                self.assertEqual(page.evaluate("typeof Chart"), "undefined")
                self.assertNotEqual(page.locator("#kpiMaxDecode").inner_text().strip(), "—")
                self.assertGreater(page.locator("#tableBody tr").count(), 0)
                self.assertEqual(page.locator("#modelCharts .chart-fallback").count(), 1)
                self.assertEqual(page.locator(".chart-box .chart-fallback").count(), 1)

                # Controls are immediately interactive during the CDN stall
                page.locator('.lang-btn[data-lang="en"]').click()
                self.assertIn(
                    "Chart library unavailable",
                    page.locator("#modelCharts .chart-fallback").inner_text(),
                )
                self.assertIn(
                    "Chart library unavailable",
                    page.locator(".chart-box .chart-fallback").inner_text(),
                )

                # Release the stalled CDN response and verify asynchronous chart hydration
                held_cdn_routes[0].fulfill(
                    status=200,
                    content_type="application/javascript",
                    headers={"Access-Control-Allow-Origin": "*"},
                    body=stub_chart_js,
                )

                page.wait_for_function(
                    "() => typeof Chart === 'function' && document.querySelectorAll('.chart-fallback').length === 0",
                    timeout=5000,
                )

                self.assertEqual(page_errors, [])
                self.assertEqual(page.locator("#modelCharts .chart-fallback").count(), 0)
                self.assertEqual(page.locator(".chart-box .chart-fallback").count(), 0)
                self.assertFalse(page.locator("#lineChart").is_hidden())
                self.assertGreater(page.locator("#modelCharts .model-chart-box").count(), 0)
                self.assertFalse(page.locator("#modelCharts .model-chart-box").first.is_hidden())

                calls = page.evaluate("window.__chartHydrationCalls")
                self.assertIn("bar", calls)
                self.assertEqual(calls.count("line"), 1, f"Expected single line chart hydration, got {calls}")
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


if __name__ == "__main__":
    unittest.main()
