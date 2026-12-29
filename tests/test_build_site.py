#!/usr/bin/env python3
"""Unit tests for strict field and type validation in harness/build_site.py."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))

import build_site  # noqa: E402


def _load_summary() -> dict:
    return json.loads((ROOT / "data" / "summary.json").read_text(encoding="utf-8"))


def _load_prompts() -> dict:
    return json.loads((ROOT / "prompts" / "diorama-100.json").read_text(encoding="utf-8"))


class TestRealRepoAssets(unittest.TestCase):
    def test_real_summary_and_prompts_pass_validation_and_match_generated_js(self) -> None:
        summary = _load_summary()
        prompts = _load_prompts()

        build_site.validate_summary(summary)
        build_site.validate_prompts(prompts)

        expected_data_js = build_site.build_data_js(summary)
        expected_prompts_js = build_site.build_prompts_js(prompts)

        self.assertEqual(
            (ROOT / "docs" / "assets" / "data.js").read_text(encoding="utf-8"),
            expected_data_js,
        )
        self.assertEqual(
            (ROOT / "docs" / "assets" / "prompts.js").read_text(encoding="utf-8"),
            expected_prompts_js,
        )


class TestValidateSummary(unittest.TestCase):
    def setUp(self) -> None:
        self.summary = _load_summary()

    def test_missing_decode_tps_raises_value_error(self) -> None:
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                data = copy.deepcopy(self.summary)
                del data[lang][0]["decode_tps"]
                with self.assertRaisesRegex(ValueError, rf"{lang}\[0\].*decode_tps"):
                    build_site.validate_summary(data)

    def test_empty_or_whitespace_required_non_empty_strings_rejected(self) -> None:
        for field in ("date", "model", "engine"):
            for bad in ("", "   ", None, 42):
                with self.subTest(field=field, bad=bad):
                    data = copy.deepcopy(self.summary)
                    data["en"][1][field] = bad
                    with self.assertRaisesRegex(ValueError, rf"en\[1\]\.{field}"):
                        build_site.validate_summary(data)

    def test_non_string_text_fields_rejected(self) -> None:
        for field in ("version", "quant", "max_tested_ctx", "ttft_detail", "tag", "notes"):
            with self.subTest(field=field):
                data = copy.deepcopy(self.summary)
                data["zh"][2][field] = 123
                with self.assertRaisesRegex(ValueError, rf"zh\[2\]\.{field}"):
                    build_site.validate_summary(data)

    def test_empty_tag_string_accepted(self) -> None:
        data = copy.deepcopy(self.summary)
        data["zh"][0]["tag"] = ""
        data["en"][0]["tag"] = ""
        build_site.validate_summary(data)

    def test_gpu_count_requires_positive_non_bool_int(self) -> None:
        for bad in ("2", 0, -1, 2.0, 1.5, True, False, None, float("inf")):
            with self.subTest(bad=bad):
                data = copy.deepcopy(self.summary)
                data["zh"][0]["gpu_count"] = bad
                with self.assertRaisesRegex(ValueError, r"zh\[0\]\.gpu_count"):
                    build_site.validate_summary(data)

    def test_decode_tps_requires_finite_non_bool_number(self) -> None:
        for bad in ("417.67", True, False, None, float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                data = copy.deepcopy(self.summary)
                data["en"][0]["decode_tps"] = bad
                with self.assertRaisesRegex(ValueError, r"en\[0\]\.decode_tps"):
                    build_site.validate_summary(data)

    def test_nullable_numeric_fields_accept_none_and_reject_invalid(self) -> None:
        valid = copy.deepcopy(self.summary)
        for lang in ("zh", "en"):
            valid[lang][0]["prefill_tps"] = None
            valid[lang][0]["ttft_short_ms"] = None
            valid[lang][0]["prefill_ctx"] = None
        build_site.validate_summary(valid)

        for field in ("prefill_tps", "ttft_short_ms"):
            for bad in ("100", True, False, float("nan"), float("inf"), float("-inf")):
                with self.subTest(field=field, bad=bad):
                    data = copy.deepcopy(self.summary)
                    data["zh"][0][field] = bad
                    with self.assertRaisesRegex(ValueError, rf"zh\[0\]\.{field}"):
                        build_site.validate_summary(data)

        for bad in ("18931", 18931.5, True, False, float("nan"), float("inf")):
            with self.subTest(field="prefill_ctx", bad=bad):
                data = copy.deepcopy(self.summary)
                data["en"][0]["prefill_ctx"] = bad
                with self.assertRaisesRegex(ValueError, r"en\[0\]\.prefill_ctx"):
                    build_site.validate_summary(data)


class TestValidatePrompts(unittest.TestCase):
    def setUp(self) -> None:
        self.prompts = _load_prompts()

    def test_empty_prompts_list_rejected(self) -> None:
        data = copy.deepcopy(self.prompts)
        data["prompts"] = []
        data["count"] = 0
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            build_site.validate_prompts(data)

    def test_non_object_prompt_item_rejected(self) -> None:
        data = copy.deepcopy(self.prompts)
        data["prompts"][0] = {"bad": True}
        with self.assertRaisesRegex(ValueError, r"prompts\[0\]\.no"):
            build_site.validate_prompts(data)

    def test_null_or_empty_required_prompt_strings_rejected(self) -> None:
        for field in ("no", "title", "difficulty", "prompt"):
            for bad in (None, "", "   ", 123):
                with self.subTest(field=field, bad=bad):
                    data = copy.deepcopy(self.prompts)
                    data["prompts"][1][field] = bad
                    with self.assertRaisesRegex(ValueError, rf"prompts\[1\]\.{field}"):
                        build_site.validate_prompts(data)

    def test_duplicate_prompt_no_rejected(self) -> None:
        data = copy.deepcopy(self.prompts)
        data["prompts"][1]["no"] = data["prompts"][0]["no"]
        with self.assertRaisesRegex(ValueError, r"prompts\[1\]\.no.*duplicate"):
            build_site.validate_prompts(data)

    def test_optional_source_allowed_missing_or_string_and_rejects_non_string(self) -> None:
        data = copy.deepcopy(self.prompts)
        del data["prompts"][0]["source"]
        build_site.validate_prompts(data)

        bad_data = copy.deepcopy(self.prompts)
        bad_data["prompts"][0]["source"] = 999
        with self.assertRaisesRegex(ValueError, r"prompts\[0\]\.source"):
            build_site.validate_prompts(bad_data)

    def test_chars_and_paragraphs_require_non_negative_non_bool_int(self) -> None:
        valid = copy.deepcopy(self.prompts)
        valid["prompts"][0]["chars"] = 0
        valid["prompts"][0]["paragraphs"] = 0
        build_site.validate_prompts(valid)

        for field in ("chars", "paragraphs"):
            for bad in (-1, 1.5, "10", True, False, None):
                with self.subTest(field=field, bad=bad):
                    data = copy.deepcopy(self.prompts)
                    data["prompts"][0][field] = bad
                    with self.assertRaisesRegex(ValueError, rf"prompts\[0\]\.{field}"):
                        build_site.validate_prompts(data)

    def test_top_level_count_optional_and_validated_when_present(self) -> None:
        no_count = copy.deepcopy(self.prompts)
        del no_count["count"]
        build_site.validate_prompts(no_count)

        for bad_count in (len(self.prompts["prompts"]) - 1, "102", True, None):
            with self.subTest(bad_count=bad_count):
                data = copy.deepcopy(self.prompts)
                data["count"] = bad_count
                with self.assertRaisesRegex(ValueError, "count"):
                    build_site.validate_prompts(data)

    def test_build_prompts_js_invokes_validate_prompts(self) -> None:
        data = copy.deepcopy(self.prompts)
        data["prompts"][0]["title"] = None
        with self.assertRaisesRegex(ValueError, r"prompts\[0\]\.title"):
            build_site.build_prompts_js(data)


if __name__ == "__main__":
    unittest.main()
