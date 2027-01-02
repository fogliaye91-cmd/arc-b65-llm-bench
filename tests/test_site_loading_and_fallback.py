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

    def test_lazy_mount_bar_charts_scroll_cleanup_print_and_fallbacks(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        chart_stub = """
        window.__chartStats = { created: 0, destroyed: 0, live: 0, barCanvases: new WeakMap() };
        window.Chart = class {
          constructor(canvas, config) {
            this.canvas = canvas;
            this.config = config;
            window.__chartStats.created += 1;
            window.__chartStats.live += 1;
            if (config && config.type === "bar" && canvas) {
              const prev = window.__chartStats.barCanvases.get(canvas) || 0;
              window.__chartStats.barCanvases.set(canvas, prev + 1);
            }
          }
          destroy() {
            window.__chartStats.destroyed += 1;
            window.__chartStats.live -= 1;
          }
        };
        """

        io_spy_init = """
        (() => {
          const NativeIO = window.IntersectionObserver;
          window.__ioStats = { created: 0, disconnected: 0, active: 0, lastRootMargin: null };
          if (typeof NativeIO === "function") {
            window.IntersectionObserver = class extends NativeIO {
              constructor(cb, opts) {
                super(cb, opts);
                this.__disconnected = false;
                window.__ioStats.created += 1;
                window.__ioStats.active += 1;
                window.__ioStats.lastRootMargin = opts ? opts.rootMargin : null;
              }
              disconnect() {
                if (!this.__disconnected) {
                  this.__disconnected = true;
                  window.__ioStats.disconnected += 1;
                  window.__ioStats.active -= 1;
                }
                return super.disconnect();
              }
            };
          }
        })();
        """

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 720})
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.add_init_script(io_spy_init)
                page.add_init_script(chart_stub)
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                self.assertEqual(page_errors, [])

                # 1. Initial load defers off-screen charts while creating all cards, fixed heights, and a11y tables
                initial = page.evaluate("""() => {
                    const cards = [...document.querySelectorAll("#modelCharts .model-chart-card")];
                    const heightsOk = cards.every(c => {
                        const box = c.querySelector(".model-chart-box");
                        return box && /^\\d+px$/.test(box.style.height);
                    });
                    const a11yOk = cards.every(c => {
                        const canvas = c.querySelector("canvas");
                        const srTable = canvas && canvas.querySelector(".sr-only table");
                        const details = c.querySelector(".chart-a11y-details table");
                        return (
                            canvas &&
                            canvas.getAttribute("role") === "img" &&
                            !!canvas.getAttribute("aria-label") &&
                            !!srTable &&
                            !!details
                        );
                    });
                    return {
                        cardCount: cards.length,
                        mountedCount: barCharts.length,
                        pendingCount: pendingBarCharts.size,
                        heightsOk,
                        a11yOk,
                        rootMargin: window.__ioStats.lastRootMargin,
                        activeObservers: window.__ioStats.active
                    };
                }""")
                self.assertGreater(initial["cardCount"], 4)
                self.assertGreater(initial["mountedCount"], 0)
                self.assertLess(initial["mountedCount"], initial["cardCount"])
                self.assertEqual(initial["mountedCount"] + initial["pendingCount"], initial["cardCount"])
                self.assertTrue(initial["heightsOk"])
                self.assertTrue(initial["a11yOk"])
                self.assertEqual(initial["rootMargin"], "250px 0px")
                self.assertEqual(initial["activeObservers"], 1)

                # 2. Scrolling through #modelCharts mounts every remaining chart once without duplicates
                card_count = initial["cardCount"]
                for idx in range(card_count):
                    page.locator("#modelCharts .model-chart-card").nth(idx).scroll_into_view_if_needed()
                page.wait_for_function("() => pendingBarCharts.size === 0", timeout=5000)

                after_scroll = page.evaluate("""() => {
                    const canvases = [...document.querySelectorAll("#modelCharts canvas")];
                    const counts = canvases.map(c => window.__chartStats.barCanvases.get(c) || 0);
                    return {
                        mountedCount: barCharts.length,
                        pendingCount: pendingBarCharts.size,
                        allMountedOnce: counts.every(n => n === 1),
                        activeObservers: window.__ioStats.active
                    };
                }""")
                self.assertEqual(after_scroll["mountedCount"], card_count)
                self.assertEqual(after_scroll["pendingCount"], 0)
                self.assertTrue(after_scroll["allMountedOnce"])
                self.assertEqual(after_scroll["activeObservers"], 0)

                # Scroll back to top before rapid control clicks
                page.evaluate("() => window.scrollTo(0, 0)")

                # 3. Rapid clicks on gpuFilter, metricToggle, palette, and language do not leak charts or observers
                page.locator('#gpuFilter .seg-btn[data-gpu="2"]').click()
                page.locator('#gpuFilter .seg-btn[data-gpu="1"]').click()
                page.locator('#gpuFilter .seg-btn[data-gpu="all"]').click()
                page.locator('#metricToggle .seg-btn[data-metric="prefill"]').click()
                page.locator('#metricToggle .seg-btn[data-metric="decode"]').click()
                page.locator('.palette-btn[data-id="02"]').click()
                page.locator('.palette-btn[data-id="04"]').click()
                page.locator('.lang-btn[data-lang="en"]').click()
                page.locator('.lang-btn[data-lang="zh"]').click()

                after_rapid = page.evaluate("""() => ({
                    liveCharts: window.__chartStats.live,
                    expectedLive: barCharts.length + (lineChart ? 1 : 0),
                    activeObservers: window.__ioStats.active,
                    mountedCount: barCharts.length,
                    pendingCount: pendingBarCharts.size
                })""")
                self.assertEqual(after_rapid["liveCharts"], after_rapid["expectedLive"])
                self.assertLessEqual(after_rapid["activeObservers"], 1)
                self.assertGreater(after_rapid["pendingCount"], 0)

                # 4. Switching to prompts tab and re-rendering does not mount hidden benchmark charts
                page.locator('.page-tab[data-page="prompts"]').click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)
                page.locator('.palette-btn[data-id="02"]').click()
                while_hidden = page.evaluate("""() => ({
                    mountedCount: barCharts.length,
                    pendingCount: pendingBarCharts.size
                })""")
                self.assertEqual(while_hidden["mountedCount"], 0)
                self.assertEqual(while_hidden["pendingCount"], card_count)

                # Returning to bench tab mounts only visible/pre-mount charts
                page.locator('.page-tab[data-page="bench"]').click()
                after_return = page.evaluate("""() => ({
                    mountedCount: barCharts.length,
                    pendingCount: pendingBarCharts.size
                })""")
                self.assertGreater(after_return["mountedCount"], 0)
                self.assertLess(after_return["mountedCount"], card_count)

                # 5. beforeprint flushes all remaining unmounted bar charts
                page.evaluate("() => window.dispatchEvent(new Event('beforeprint'))")
                after_print = page.evaluate("""() => ({
                    mountedCount: barCharts.length,
                    pendingCount: pendingBarCharts.size,
                    activeObservers: window.__ioStats.active
                })""")
                self.assertEqual(after_print["mountedCount"], card_count)
                self.assertEqual(after_print["pendingCount"], 0)
                self.assertEqual(after_print["activeObservers"], 0)

                # 6. Fallback when IntersectionObserver is unavailable mounts all charts immediately
                no_io = page.evaluate("""() => {
                    const savedIO = window.IntersectionObserver;
                    window.IntersectionObserver = undefined;
                    try {
                        renderBarChart();
                        return {
                            mountedCount: barCharts.length,
                            pendingCount: pendingBarCharts.size
                        };
                    } finally {
                        window.IntersectionObserver = savedIO;
                    }
                }""")
                self.assertEqual(no_io["mountedCount"], card_count)
                self.assertEqual(no_io["pendingCount"], 0)
                self.assertEqual(page_errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
