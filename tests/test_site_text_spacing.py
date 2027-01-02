#!/usr/bin/env python3
"""Playwright regression tests for WCAG 2.2 SC 1.4.12 text-spacing wrapping on KPI subtitles and prompt titles."""

from __future__ import annotations

import functools
import http.server
import os
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"

WCAG_TEXT_SPACING_CSS = """
* {
  line-height: 1.5 !important;
  letter-spacing: 0.12em !important;
  word-spacing: 0.16em !important;
}
p {
  margin-bottom: 2em !important;
}
"""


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


class TestTextSpacingWrapping(unittest.TestCase):
    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def _assert_no_overflow(self, page, selector: str, viewport_label: str) -> None:
        results = page.evaluate(
            """(sel) => Array.from(document.querySelectorAll(sel)).map((el, idx) => {
                const style = getComputedStyle(el);
                return {
                    idx,
                    id: el.id || '',
                    text: (el.textContent || '').trim(),
                    scrollWidth: el.scrollWidth,
                    clientWidth: el.clientWidth,
                    whiteSpace: style.whiteSpace,
                    overflow: style.overflow,
                    overflowWrap: style.overflowWrap,
                };
            })""",
            selector,
        )
        self.assertGreater(len(results), 0, f"Expected elements matching {selector} on {viewport_label}")
        for item in results:
            self.assertEqual(
                item["whiteSpace"],
                "normal",
                f"{viewport_label} {selector}[{item['idx']}] ({item['id']}) white-space must be normal",
            )
            self.assertEqual(
                item["overflow"],
                "visible",
                f"{viewport_label} {selector}[{item['idx']}] ({item['id']}) overflow must be visible",
            )
            self.assertEqual(
                item["overflowWrap"],
                "anywhere",
                f"{viewport_label} {selector}[{item['idx']}] ({item['id']}) overflow-wrap must be anywhere",
            )
            self.assertLessEqual(
                item["scrollWidth"],
                item["clientWidth"],
                f"{viewport_label} {selector}[{item['idx']}] ({item['id']}) clipped by "
                f"{item['scrollWidth'] - item['clientWidth']}px: {item['text']!r}",
            )

    def test_kpi_subtitles_and_prompt_titles_wrap_under_wcag_1_4_12(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        viewports = [
            ("desktop", {"width": 1280, "height": 900}),
            ("mobile", {"width": 375, "height": 812}),
        ]

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                for label, vp in viewports:
                    page = browser.new_page(viewport=vp)
                    page.route(
                        "https://cdn.jsdelivr.net/**",
                        lambda route: route.fulfill(
                            status=200,
                            content_type="application/javascript",
                            body="window.Chart = class { constructor() {} destroy() {} };",
                        ),
                    )
                    page.goto(srv.url, wait_until="networkidle")
                    page.add_style_tag(content=WCAG_TEXT_SPACING_CSS)

                    # Verify KPI subtitles in default Chinese and English
                    self._assert_no_overflow(page, ".kpi-sub", f"{label}-zh")
                    page.locator('.lang-btn[data-lang="en"]').click()
                    self._assert_no_overflow(page, ".kpi-sub", f"{label}-en")
                    page.locator('.lang-btn[data-lang="zh"]').click()

                    # Verify long unbroken token wraps cleanly inside .kpi-card
                    card_overflow = page.evaluate(
                        """() => {
                            const sub = document.getElementById('kpiMaxDecodeSub');
                            const card = sub.closest('.kpi-card');
                            const beforeWidth = card.getBoundingClientRect().width;
                            sub.textContent = 'SuperLongUnbrokenModelIdentifier-v4.1-Q4_K_XL-2xB65-xeserve_v0.19.0_build20261223';
                            const afterWidth = card.getBoundingClientRect().width;
                            return {
                                beforeWidth,
                                afterWidth,
                                subScrollWidth: sub.scrollWidth,
                                subClientWidth: sub.clientWidth,
                                cardScrollWidth: card.scrollWidth,
                                cardClientWidth: card.clientWidth,
                            };
                        }"""
                    )
                    self.assertLessEqual(
                        card_overflow["subScrollWidth"],
                        card_overflow["subClientWidth"],
                        f"{label} long unbroken token clipped in #kpiMaxDecodeSub: {card_overflow}",
                    )
                    self.assertLessEqual(
                        card_overflow["afterWidth"],
                        card_overflow["beforeWidth"] + 1.0,
                        f"{label} long unbroken token widened .kpi-card: {card_overflow}",
                    )

                    # Switch to prompts tab and verify prompt titles and alignment
                    page.locator('.page-tab[data-page="prompts"]').click()
                    page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)

                    align_items = page.evaluate(
                        "() => getComputedStyle(document.querySelector('.prompt-item')).alignItems"
                    )
                    self.assertIn(
                        align_items,
                        ("flex-start", "flow-start"),
                        f"{label} .prompt-item must use align-items: flex-start",
                    )
                    self._assert_no_overflow(page, ".prompt-item .t", f"{label}-prompts")
                    page.close()
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
