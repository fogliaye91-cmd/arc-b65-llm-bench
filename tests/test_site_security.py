#!/usr/bin/env python3
"""Unit and headless-browser regression tests for dashboard XSS protection and build-time validation."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))

import build_site  # noqa: E402


def _load_valid_summary() -> dict:
    return json.loads((ROOT / "data" / "summary.json").read_text(encoding="utf-8"))


def _load_valid_prompts() -> dict:
    return json.loads((ROOT / "prompts" / "diorama-100.json").read_text(encoding="utf-8"))


class TestBuildSiteValidation(unittest.TestCase):
    def test_valid_summary_passes(self) -> None:
        summary = _load_valid_summary()
        build_site.validate_summary(summary)

    def test_summary_allows_optional_nulls(self) -> None:
        summary = _load_valid_summary()
        for lang in ("zh", "en"):
            rec = summary[lang][0]
            rec["prefill_tps"] = None
            rec["prefill_ctx"] = None
            rec["ttft_short_ms"] = None
            rec["tag"] = None
            rec["ttft_detail"] = None
        build_site.validate_summary(summary)

    def test_summary_rejects_non_string_text_fields(self) -> None:
        text_fields = (
            "date",
            "model",
            "engine",
            "version",
            "quant",
            "max_tested_ctx",
            "ttft_detail",
            "tag",
        )
        for field in text_fields:
            with self.subTest(field=field):
                summary = _load_valid_summary()
                summary["zh"][0][field] = 12345
                with self.assertRaisesRegex(ValueError, field):
                    build_site.validate_summary(summary)

    def test_summary_rejects_non_numeric_and_bool_numeric_fields(self) -> None:
        numeric_fields = (
            "gpu_count",
            "decode_tps",
            "prefill_tps",
            "prefill_ctx",
            "ttft_short_ms",
        )
        for field in numeric_fields:
            for bad_value in ('10<span data-xss-marker="num">x</span>', True, float("nan")):
                with self.subTest(field=field, bad_value=bad_value):
                    summary = _load_valid_summary()
                    summary["zh"][0][field] = bad_value
                    with self.assertRaisesRegex(ValueError, field):
                        build_site.validate_summary(summary)

    def test_summary_rejects_null_for_required_numeric_fields(self) -> None:
        for field in ("gpu_count", "decode_tps"):
            with self.subTest(field=field):
                summary = _load_valid_summary()
                summary["zh"][0][field] = None
                with self.assertRaisesRegex(ValueError, field):
                    build_site.validate_summary(summary)

    def test_valid_prompts_pass(self) -> None:
        prompts = _load_valid_prompts()
        out = build_site.build_prompts_js(prompts)
        self.assertIn("window.PROMPT_DATA =", out)

    def test_prompts_reject_non_dict_entry(self) -> None:
        prompts = _load_valid_prompts()
        prompts["prompts"][0] = "not-a-dict"
        with self.assertRaisesRegex(ValueError, r"prompts\[0\] must be an object"):
            build_site.build_prompts_js(prompts)

    def test_prompts_reject_non_string_text_fields(self) -> None:
        for field in ("no", "title", "difficulty", "prompt", "source"):
            with self.subTest(field=field):
                prompts = _load_valid_prompts()
                prompts["prompts"][0][field] = 999
                with self.assertRaisesRegex(ValueError, field):
                    build_site.build_prompts_js(prompts)

    def test_prompts_reject_non_int_numeric_fields(self) -> None:
        for field, bad_value in (
            ("chars", '99<span data-xss-marker="chars">c</span>'),
            ("paragraphs", '2<span data-xss-marker="paras">p</span>'),
            ("chars", 12.5),
            ("paragraphs", True),
            ("chars", None),
        ):
            with self.subTest(field=field, bad_value=bad_value):
                prompts = _load_valid_prompts()
                prompts["prompts"][0][field] = bad_value
                with self.assertRaisesRegex(ValueError, field):
                    build_site.build_prompts_js(prompts)


class TestDashboardXssRegression(unittest.TestCase):
    def _setup_temp_repo(self, tmp: Path) -> None:
        shutil.copytree(ROOT / "docs", tmp / "docs")
        shutil.copytree(ROOT / "harness", tmp / "harness")
        shutil.copytree(ROOT / "data", tmp / "data")
        shutil.copytree(ROOT / "prompts", tmp / "prompts")

    def _launch_browser(self, playwright):
        chrome_path = "/usr/bin/google-chrome"
        launch_kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if os.path.exists(chrome_path):
            launch_kwargs["executable_path"] = chrome_path
        return playwright.chromium.launch(**launch_kwargs)

    def test_build_site_blocks_injected_prompt_numeric_strings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            self._setup_temp_repo(tmp)
            prompts_path = tmp / "prompts" / "diorama-100.json"
            prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
            prompts["prompts"][0]["chars"] = '99<span data-xss-marker="chars">c</span>'
            prompts["prompts"][0]["paragraphs"] = '2<span data-xss-marker="paras">p</span>'
            prompts_path.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(tmp / "harness" / "build_site.py")],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0, "build_site.py must reject non-integer chars/paragraphs")
            self.assertIn("must be an integer", proc.stderr)

    def test_headless_browser_escapes_all_dashboard_sinks(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright is not installed")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            self._setup_temp_repo(tmp)

            # 1) Inject inert HTML markers and title attribute breakouts into string fields
            #    of data/summary.json and prompts/diorama-100.json and run build_site.py.
            summary_path = tmp / "data" / "summary.json"
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            for lang in ("zh", "en"):
                rec = copy.deepcopy(summary[lang][0])
                rec["date"] = '2026-12-28<span data-xss-marker="date">d</span>'
                rec["model"] = 'demo<span data-xss-marker="model">m</span> (★×·—※)'
                rec["tag"] = '★<span data-xss-marker="tag">t</span>'
                rec["engine"] = 'B-Line<span data-xss-marker="engine">e</span>'
                rec["version"] = 'v1.0<span data-xss-marker="ver">v</span>'
                rec["quant"] = 'W4A16<span data-xss-marker="quant">q</span>'
                rec["max_tested_ctx"] = '90K<span data-xss-marker="ctx">x</span>'
                rec["ttft_detail"] = '10ms" data-xss-attr="ttft'
                summary[lang].insert(0, rec)
            summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

            prompts_path = tmp / "prompts" / "diorama-100.json"
            prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
            prompts["prompts"][0]["title"] = 'title<span data-xss-marker="ptitle">pt</span>'
            prompts["prompts"][0]["source"] = 'src<span data-xss-marker="psrc">ps</span>'
            prompts_path.write_text(json.dumps(prompts, ensure_ascii=False, indent=2), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(tmp / "harness" / "build_site.py")],
                cwd=tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"build_site.py failed: {proc.stderr}")

            # 2) Also verify frontend defense-in-depth if numeric fields were tampered with
            #    directly in docs/assets/data.js and docs/assets/prompts.js.
            tampered_prompts = copy.deepcopy(prompts)
            tampered_prompts["prompts"][0]["chars"] = '99<span data-xss-marker="chars">c</span>'
            tampered_prompts["prompts"][0]["paragraphs"] = '2<span data-xss-marker="paras">p</span>'
            (tmp / "docs" / "assets" / "prompts.js").write_text(
                f"window.PROMPT_DATA = {json.dumps(tampered_prompts, ensure_ascii=False)};\n",
                encoding="utf-8",
            )

            tampered_bench = copy.deepcopy(summary["zh"])
            tampered_bench[0]["prefill_ctx"] = '18931<span data-xss-marker="pctx">pc</span>'
            tampered_bench[0]["ttft_short_ms"] = '33<span data-xss-marker="ttftms">tm</span>'
            (tmp / "docs" / "assets" / "data.js").write_text(
                f"const BENCH_DATA = {json.dumps(tampered_bench, ensure_ascii=False)};\n"
                f"const DATA_EN = {json.dumps(summary['translations_en'], ensure_ascii=False)};\n",
                encoding="utf-8",
            )

            xss_selector = (
                "#modelCharts [data-xss-marker], "
                "#tableBody [data-xss-marker], "
                "#tableBody [data-xss-attr], "
                "#promptList [data-xss-marker], "
                "#promptDetail [data-xss-marker]"
            )

            with sync_playwright() as p:
                browser = self._launch_browser(p)
                try:
                    page = browser.new_page()
                    page_errors: list[str] = []
                    page.on("pageerror", lambda err: page_errors.append(str(err)))

                    # Stub external Chart.js CDN for fast, deterministic offline execution.
                    page.route(
                        "**/chart.umd.min.js",
                        lambda route: route.fulfill(
                            status=200,
                            content_type="application/javascript",
                            body="window.Chart = class { constructor() {} destroy() {} };",
                        ),
                    )

                    page.goto((tmp / "docs" / "index.html").as_uri(), wait_until="load")

                    # Verify zero page errors (also confirms `esc` is hoisted before updateAll)
                    self.assertEqual(page_errors, [], f"Uncaught page errors: {page_errors}")

                    # Verify zero injected XSS nodes/attributes in default (zh) view
                    self.assertEqual(page.locator(xss_selector).count(), 0)

                    # Verify literal payloads rendered safely as text (and special chars preserved)
                    table_text = page.locator("#tableBody").inner_text()
                    self.assertIn('demo<span data-xss-marker="model">m</span> (★×·—※)', table_text)
                    self.assertNotIn("&amp;", table_text)

                    charts_text = page.locator("#modelCharts").inner_text()
                    self.assertIn('demo<span data-xss-marker="model">m</span> (★×·—※)', charts_text)

                    # Switch to prompts tab and inspect list + detail
                    page.locator('.page-tab[data-page="prompts"]').click()
                    page.locator("#promptList .prompt-item").first.wait_for()
                    self.assertEqual(page.locator(xss_selector).count(), 0)
                    prompt_list_text = page.locator("#promptList").inner_text()
                    prompt_detail_text = page.locator("#promptDetail").inner_text()
                    self.assertIn('99<span data-xss-marker="chars">c</span>', prompt_list_text)
                    self.assertIn('99<span data-xss-marker="chars">c</span>', prompt_detail_text)
                    self.assertIn('2<span data-xss-marker="paras">p</span>', prompt_detail_text)

                    # Toggle language to EN and re-check all sinks
                    page.locator('.lang-btn[data-lang="en"]').click()
                    self.assertEqual(page.locator(xss_selector).count(), 0)
                    self.assertEqual(page_errors, [], f"Uncaught page errors after lang switch: {page_errors}")
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
