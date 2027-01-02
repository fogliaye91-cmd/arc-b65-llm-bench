#!/usr/bin/env python3
"""Unit and Playwright DOM tests for conditional zh-CN lang markup on prompt source and toast."""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
INDEX_HTML = DOCS_DIR / "index.html"
PROMPTS_JSON = ROOT / "prompts" / "diorama-100.json"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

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


class TestPromptLangMarkupStatic(unittest.TestCase):
    def test_index_html_has_cjk_helper_and_conditional_lang(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("function hasChinese(text)", html)
        self.assertIn(r"/[\u3400-\u9FFF]/", html)
        self.assertIn('hasChinese(p.source) ? \' lang="zh-CN"\' : ""', html)
        self.assertIn('titleSpan.lang = "zh-CN"', html)

    def test_dataset_has_both_chinese_and_ascii_sources(self) -> None:
        data = json.loads(PROMPTS_JSON.read_text(encoding="utf-8"))
        prompts = data["prompts"]
        cjk_re = re.compile(r"[\u3400-\u9FFF]")
        ascii_nos = [p["no"] for p in prompts if p.get("source") and not cjk_re.search(p["source"])]
        chinese_nos = [p["no"] for p in prompts if p.get("source") and cjk_re.search(p["source"])]
        self.assertEqual(ascii_nos, ["03", "11", "17"])
        self.assertEqual(len(chinese_nos), 99)


class TestPromptLangMarkupDOM(unittest.TestCase):
    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-gpu"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def test_source_and_toast_lang_markup_in_en_and_zh_modes(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with _LocalDocsServer(DOCS_DIR) as srv, sync_playwright() as p:
            browser = self._launch_browser(p)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page_errors: list[str] = []
                console_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "console",
                    lambda msg: console_errors.append(msg.text)
                    if msg.type == "error" and "net::ERR_FAILED" not in msg.text
                    else None,
                )

                # Stub Chart.js offline and mock clipboard for deterministic copy testing
                page.add_init_script(
                    """
                    if (typeof window.Chart === 'undefined') {
                      window.Chart = class { constructor() {} destroy() {} update() {} };
                    }
                    window.__mockClipboardFail = false;
                    Object.defineProperty(navigator, 'clipboard', {
                      configurable: true,
                      value: {
                        writeText: async (txt) => {
                          if (window.__mockClipboardFail) throw new Error('denied');
                          window.__lastCopied = txt;
                        }
                      }
                    });
                    """
                )
                page.route("**/chart.umd.js*", lambda route: route.abort())

                page.goto(srv.url, wait_until="domcontentloaded")
                # Switch to English mode and open Prompts tab
                page.locator('#langSwitch button[data-lang="en"]').click()
                self.assertEqual(page.evaluate("document.documentElement.lang"), "en")

                page.locator("#tab-prompts").click()
                page.locator(".prompt-item").first.wait_for(state="visible", timeout=5000)

                # 1. Chinese p.source records must have lang="zh-CN" on the source <b>
                for no in ("00", "01"):
                    page.locator(f'.prompt-item[data-no="{no}"]').click()
                    source_info = page.evaluate(
                        """() => {
                          const spans = Array.from(document.querySelectorAll('#promptDetail .prompt-meta > span'));
                          const srcSpan = spans.find(s => s.textContent.trim().startsWith('Source'));
                          const b = srcSpan ? srcSpan.querySelector('b') : null;
                          return b ? { text: b.textContent, lang: b.getAttribute('lang') } : null;
                        }"""
                    )
                    self.assertIsNotNone(source_info, f"Source metadata missing for prompt {no}")
                    self.assertEqual(source_info["lang"], "zh-CN", f"Expected lang='zh-CN' for prompt {no}")

                # Existing heading and prompt body lang="zh-CN" remain intact
                self.assertEqual(
                    page.locator("#promptDetail h3").get_attribute("lang"),
                    "zh-CN",
                )
                self.assertEqual(
                    page.locator("#promptDetail .prompt-body").get_attribute("lang"),
                    "zh-CN",
                )

                # 2. ASCII-only p.source records (03, 11, 17) must NOT have lang attribute
                for no in ("03", "11", "17"):
                    page.locator(f'.prompt-item[data-no="{no}"]').click()
                    source_info = page.evaluate(
                        """() => {
                          const spans = Array.from(document.querySelectorAll('#promptDetail .prompt-meta > span'));
                          const srcSpan = spans.find(s => s.textContent.trim().startsWith('Source'));
                          const b = srcSpan ? srcSpan.querySelector('b') : null;
                          return b ? { text: b.textContent, lang: b.getAttribute('lang') } : null;
                        }"""
                    )
                    self.assertIsNotNone(source_info, f"Source metadata missing for prompt {no}")
                    self.assertIsNone(
                        source_info["lang"],
                        f"ASCII source for prompt {no} ({source_info['text']!r}) should not have lang attribute",
                    )

                # 3. Copy prompt in English mode wraps Chinese p.title in <span lang="zh-CN">
                page.locator('.prompt-item[data-no="00"]').click()
                page.locator("#copyPromptBtn").click()
                toast_en = page.evaluate(
                    """() => {
                      const el = document.getElementById('promptToast');
                      const span = el.querySelector('span[lang="zh-CN"]');
                      return {
                        role: el.getAttribute('role'),
                        ariaLive: el.getAttribute('aria-live'),
                        text: el.textContent,
                        spanText: span ? span.textContent : null,
                        spanCount: el.querySelectorAll('span').length,
                      };
                    }"""
                )
                self.assertEqual(toast_en["role"], "status")
                self.assertEqual(toast_en["ariaLive"], "polite")
                self.assertEqual(toast_en["spanCount"], 1)
                self.assertIsNotNone(toast_en["spanText"])
                self.assertEqual(toast_en["text"], f'Copied "00 {toast_en["spanText"]}"')

                # 4. Copy failure in English mode stays plain text with no lang span
                page.evaluate(
                    """() => {
                      window.__mockClipboardFail = true;
                      document.execCommand = () => false;
                    }"""
                )
                page.locator("#copyPromptBtn").click()
                toast_fail = page.evaluate(
                    """() => {
                      const el = document.getElementById('promptToast');
                      return {
                        text: el.textContent,
                        childElementCount: el.childElementCount,
                      };
                    }"""
                )
                self.assertEqual(toast_fail["text"], "Copy failed — please select the text manually")
                self.assertEqual(toast_fail["childElementCount"], 0)

                # 5. Copy in Chinese mode stays plain text with no redundant lang span
                page.evaluate("window.__mockClipboardFail = false;")
                page.locator('#langSwitch button[data-lang="zh"]').click()
                self.assertEqual(page.evaluate("document.documentElement.lang"), "zh-CN")
                page.locator("#copyPromptBtn").click()
                toast_zh = page.evaluate(
                    """() => {
                      const el = document.getElementById('promptToast');
                      return {
                        text: el.textContent,
                        childElementCount: el.childElementCount,
                      };
                    }"""
                )
                self.assertTrue(toast_zh["text"].startswith("已复制「00 "))
                self.assertEqual(toast_zh["childElementCount"], 0)

                # 6. XSS safety: HTML tags in title are rendered as plain text inside <span lang="zh-CN">
                page.locator('#langSwitch button[data-lang="en"]').click()
                xss_result = page.evaluate(
                    """async () => {
                      await copyPrompt({ no: '99', title: '测试<img src=x onerror=alert(1)>', prompt: 'body' });
                      const el = document.getElementById('promptToast');
                      const span = el.querySelector('span[lang="zh-CN"]');
                      return {
                        imgCount: el.querySelectorAll('img').length,
                        spanText: span ? span.textContent : null,
                      };
                    }"""
                )
                self.assertEqual(xss_result["imgCount"], 0)
                self.assertEqual(xss_result["spanText"], "测试<img src=x onerror=alert(1)>")

                self.assertEqual(page_errors, [])
                self.assertEqual(console_errors, [])
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
