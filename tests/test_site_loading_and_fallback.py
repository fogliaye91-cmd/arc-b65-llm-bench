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

    def test_palette_switch_updates_charts_in_place_without_dom_rebuild(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        chart_stub = """
        window.__chartStats = { created: 0, destroyed: 0, updates: [], instances: [] };
        window.Chart = class {
          constructor(target, config) {
            this.target = target;
            this.type = config.type;
            this.data = config.data;
            this.options = config.options;
            this.updateModes = [];
            this.destroyed = false;
            window.__chartStats.created += 1;
            window.__chartStats.instances.push(this);
          }
          update(mode) {
            this.updateModes.push(mode);
            window.__chartStats.updates.push({ type: this.type, mode });
          }
          destroy() {
            this.destroyed = true;
            window.__chartStats.destroyed += 1;
          }
        };
        """

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.add_init_script(chart_stub)
                page.route("https://cdn.jsdelivr.net/**", lambda route: route.abort("failed"))

                page.goto(srv.url, wait_until="networkidle")
                self.assertEqual(page_errors, [])

                initial = page.evaluate("""() => {
                    window.__initialCards = [...document.querySelectorAll('.model-chart-card')];
                    window.__initialCanvases = [...document.querySelectorAll('canvas')];
                    return {
                        created: window.__chartStats.created,
                        destroyed: window.__chartStats.destroyed,
                        cardCount: window.__initialCards.length,
                        canvasCount: window.__initialCanvases.length,
                        paletteIds: [...document.querySelectorAll('#paletteBar .palette-btn')].map(b => b.dataset.id),
                    };
                }""")
                self.assertGreater(initial["cardCount"], 0)
                self.assertEqual(initial["created"], initial["cardCount"] + 1)
                self.assertEqual(initial["destroyed"], 0)
                self.assertGreaterEqual(len(initial["paletteIds"]), 2)

                # Switch through every palette and back to the first
                switch_order = initial["paletteIds"][1:] + [initial["paletteIds"][0]]
                expected_updates_per_chart = 0
                for pid in switch_order:
                    page.locator(f'#paletteBar .palette-btn[data-id="{pid}"]').click()
                    expected_updates_per_chart += 1
                    self.assertEqual(page_errors, [])

                    check = page.evaluate("""(pid) => {
                        const p = PALETTES.find(x => x.id === pid);
                        const theme = getChartTheme(p);
                        const cards = [...document.querySelectorAll('.model-chart-card')];
                        const canvases = [...document.querySelectorAll('canvas')];
                        const cardsIntact = cards.length === window.__initialCards.length
                            && cards.every((el, i) => el === window.__initialCards[i]);
                        const canvasesIntact = canvases.length === window.__initialCanvases.length
                            && canvases.every((el, i) => el === window.__initialCanvases[i]);

                        const barInstances = window.__chartStats.instances.filter(c => c.type === 'bar' && !c.destroyed);
                        const lineInstances = window.__chartStats.instances.filter(c => c.type === 'line' && !c.destroyed);

                        const barMismatches = [];
                        for (const c of barInstances) {
                            const ds = c.data.datasets[0];
                            const expectedColors = c.data.labels.map(lbl => lbl.includes('2×') ? p.dualBar : p.singleBar);
                            if (JSON.stringify(ds.backgroundColor) !== JSON.stringify(expectedColors)) {
                                barMismatches.push('backgroundColor');
                            }
                            if (c.options.scales.x.grid.color !== theme.gridColor) barMismatches.push('x.grid.color');
                            if (c.options.scales.x.ticks.color !== p.textMuted) barMismatches.push('x.ticks.color');
                            if (c.options.scales.x.ticks.font.family !== theme.chartFont) barMismatches.push('x.ticks.font');
                            if (c.options.scales.y.ticks.color !== p.textMain) barMismatches.push('y.ticks.color');
                            if (c.options.scales.y.ticks.font.family !== theme.chartFont) barMismatches.push('y.ticks.font');
                            if (c.options.plugins.tooltip.backgroundColor !== theme.tooltipStyle.backgroundColor) barMismatches.push('tooltip.bg');
                            if (c.options.plugins.tooltip.titleColor !== theme.tooltipStyle.titleColor) barMismatches.push('tooltip.title');
                            if (c.options.plugins.tooltip.bodyColor !== theme.tooltipStyle.bodyColor) barMismatches.push('tooltip.body');
                            if (c.options.plugins.tooltip.borderColor !== theme.tooltipStyle.borderColor) barMismatches.push('tooltip.border');
                            if (typeof c.options.plugins.tooltip.callbacks.afterLabel !== 'function') barMismatches.push('tooltip.callback');
                        }

                        const lineMismatches = [];
                        const lc = lineInstances[0];
                        if (!lc) {
                            lineMismatches.push('missing-line-chart');
                        } else {
                            const ds0 = lc.data.datasets[0];
                            const ds1 = lc.data.datasets[1];
                            const expectedFill = hexToRgba(p.dualBar, theme.isIce ? 0.10 : 0.06);
                            if (ds0.borderColor !== p.dualBar) lineMismatches.push('ds0.borderColor');
                            if (ds0.backgroundColor !== expectedFill) lineMismatches.push('ds0.backgroundColor');
                            if (ds0.pointBackgroundColor !== p.bgSurface) lineMismatches.push('ds0.pointBackgroundColor');
                            if (ds0.pointBorderColor !== p.dualBar) lineMismatches.push('ds0.pointBorderColor');
                            if (ds1.borderColor !== p.singleBar) lineMismatches.push('ds1.borderColor');
                            if (ds1.backgroundColor !== p.singleBar) lineMismatches.push('ds1.backgroundColor');
                            if (ds1.pointBackgroundColor !== p.bgSurface) lineMismatches.push('ds1.pointBackgroundColor');
                            if (ds1.pointBorderColor !== p.singleBar) lineMismatches.push('ds1.pointBorderColor');
                            if (lc.options.plugins.legend.labels.color !== p.textMain) lineMismatches.push('legend.color');
                            if (lc.options.plugins.legend.labels.font.family !== theme.chartFont) lineMismatches.push('legend.font');
                            if (lc.options.plugins.tooltip.backgroundColor !== theme.tooltipStyle.backgroundColor) lineMismatches.push('tooltip.bg');
                            if (lc.options.plugins.tooltip.titleColor !== theme.tooltipStyle.titleColor) lineMismatches.push('tooltip.title');
                            if (lc.options.plugins.tooltip.bodyColor !== theme.tooltipStyle.bodyColor) lineMismatches.push('tooltip.body');
                            if (lc.options.plugins.tooltip.borderColor !== theme.tooltipStyle.borderColor) lineMismatches.push('tooltip.border');
                            if (typeof lc.options.plugins.tooltip.callbacks.afterLabel !== 'function') lineMismatches.push('tooltip.callback');
                            if (lc.options.scales.x.ticks.color !== p.textMuted) lineMismatches.push('x.ticks.color');
                            if (lc.options.scales.x.ticks.font.family !== theme.chartFont) lineMismatches.push('x.ticks.font');
                            if (lc.options.scales.y.grid.color !== theme.gridColor) lineMismatches.push('y.grid.color');
                            if (lc.options.scales.y.ticks.color !== p.textMuted) lineMismatches.push('y.ticks.color');
                            if (lc.options.scales.y.ticks.font.family !== theme.chartFont) lineMismatches.push('y.ticks.font');
                        }

                        const allModesNone = window.__chartStats.instances.every(
                            c => c.updateModes.every(m => m === 'none')
                        );
                        const minUpdateCount = Math.min(...window.__chartStats.instances.map(c => c.updateModes.length));
                        const maxUpdateCount = Math.max(...window.__chartStats.instances.map(c => c.updateModes.length));

                        return {
                            created: window.__chartStats.created,
                            destroyed: window.__chartStats.destroyed,
                            cardsIntact,
                            canvasesIntact,
                            barMismatches,
                            lineMismatches,
                            allModesNone,
                            minUpdateCount,
                            maxUpdateCount,
                        };
                    }""", pid)

                    self.assertEqual(check["created"], initial["created"])
                    self.assertEqual(check["destroyed"], 0)
                    self.assertTrue(check["cardsIntact"])
                    self.assertTrue(check["canvasesIntact"])
                    self.assertEqual(check["barMismatches"], [])
                    self.assertEqual(check["lineMismatches"], [])
                    self.assertTrue(check["allModesNone"])
                    self.assertEqual(check["minUpdateCount"], expected_updates_per_chart)
                    self.assertEqual(check["maxUpdateCount"], expected_updates_per_chart)

                # Zero-row filter edge case: #modelCharts shows noBarData notice and is not rebuilt on palette switch
                page.locator("#searchInput").fill("__no_such_model_xyz__")
                page.wait_for_function("() => document.querySelectorAll('.model-chart-card').length === 0", timeout=3000)
                before_empty = page.evaluate("""() => {
                    window.__emptyNotice = document.getElementById('modelCharts').firstElementChild;
                    return {
                        hasNotice: !!window.__emptyNotice,
                        created: window.__chartStats.created,
                        destroyed: window.__chartStats.destroyed,
                    };
                }""")
                self.assertTrue(before_empty["hasNotice"])

                page.locator(f'#paletteBar .palette-btn[data-id="{initial["paletteIds"][1]}"]').click()
                after_empty = page.evaluate("""() => ({
                    noticeIntact: document.getElementById('modelCharts').firstElementChild === window.__emptyNotice,
                    created: window.__chartStats.created,
                    destroyed: window.__chartStats.destroyed,
                })""")
                self.assertEqual(page_errors, [])
                self.assertTrue(after_empty["noticeIntact"])
                self.assertEqual(after_empty["created"], before_empty["created"])
                self.assertEqual(after_empty["destroyed"], before_empty["destroyed"])
            finally:
                browser.close()

    def test_palette_switch_offline_without_chartjs(self) -> None:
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
                self.assertEqual(page_errors, [])

                palette_ids = page.evaluate(
                    "() => [...document.querySelectorAll('#paletteBar .palette-btn')].map(b => b.dataset.id)"
                )
                for pid in palette_ids:
                    page.locator(f'#paletteBar .palette-btn[data-id="{pid}"]').click()
                    state = page.evaluate("""(pid) => {
                        const p = PALETTES.find(x => x.id === pid);
                        const root = document.documentElement.style;
                        return {
                            bgPage: root.getPropertyValue('--bg-page').trim(),
                            dualBar: root.getPropertyValue('--dual-bar').trim(),
                            expectedBg: p.bgPage,
                            expectedDual: p.dualBar,
                            glass: document.documentElement.dataset.glass || null,
                            barFallbackVisible: !!document.querySelector('#modelCharts .chart-fallback'),
                            trendFallbackVisible: !!document.querySelector('.chart-box .chart-fallback'),
                        };
                    }""", pid)
                    self.assertEqual(page_errors, [])
                    self.assertEqual(state["bgPage"], state["expectedBg"])
                    self.assertEqual(state["dualBar"], state["expectedDual"])
                    self.assertEqual(state["glass"], "ice" if pid == "02" else None)
                    self.assertTrue(state["barFallbackVisible"])
                    self.assertTrue(state["trendFallbackVisible"])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
