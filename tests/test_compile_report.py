#!/usr/bin/env python3
"""Unit and CLI tests for harness/compile_report.py."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "harness" / "compile_report.py"
sys.path.insert(0, str(ROOT / "harness"))

import compile_report  # noqa: E402


def _sample_results():
    return {
        "schema": 1,
        "model": "Sample-Model",
        "suites": {
            "speed": {
                "cells": {
                    "p0_reasoning_g1024": {
                        "cell": "p0_reasoning_g1024",
                        "median": {
                            "prompt_tokens": 128,
                            "completion_tokens": 512,
                            "ttft_s": 0.25,
                            "cold_input_rate": 512.0,
                            "post_first_rate": 42.5,
                            "tpot_s": 0.0235,
                            "e2e_s": 12.3,
                        },
                        "n_valid": 3,
                        "n": 3,
                    },
                    "p8192_summarize_g512": {
                        "cell": "p8192_summarize_g512",
                        "median": {
                            "prompt_tokens": 8192,
                            "completion_tokens": 256,
                            "ttft_s": 2.4,
                            "cold_input_rate": 3413.3,
                            "post_first_rate": 39.0,
                            "tpot_s": 0.0256,
                            "e2e_s": 9.0,
                        },
                        "n_valid": 3,
                        "n": 3,
                    },
                }
            }
        },
    }


def _sample_identity():
    return {
        "run_id": "20261228-sample",
        "hardware": {"gpu_count": 2, "gpu_model": "Intel Arc Pro B65"},
        "engine": {"name": "xe-serve", "version_or_commit": "v0.19.0"},
        "model": {"family": "Sample-Model-32B"},
        "quant_disclosure": {"weights": "INT4", "kv": "FP16"},
        "runtime": {"context_tokens": 32768},
        "protocol": {"date_utc": "2026-12-28", "n": 3, "tier": "A"},
    }


def _sample_parity_summary():
    return {
        "spec_parity": {
            "status": "pass",
            "identity": "20/20",
        }
    }


def _run_cli(args, cwd=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


class TestCompileReportValidation(unittest.TestCase):
    def test_valid_run_renders_report_and_rows(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-valid"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )
            (run_dir / "identity.json").write_text(
                json.dumps(_sample_identity()), encoding="utf-8"
            )
            (run_dir / "parity-summary.json").write_text(
                json.dumps(_sample_parity_summary()), encoding="utf-8"
            )

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertIn("# Sample-Model-32B 测速表 — 2026-12-28", proc.stdout)
            self.assertIn("p0_reasoning_g1024", proc.stdout)
            self.assertIn("`pass 20/20`", proc.stdout)

            proc_compact = _run_cli(["--run", str(run_dir), "--md-row"])
            self.assertEqual(proc_compact.returncode, 0, proc_compact.stderr)
            self.assertIn("| Sample-Model-32B | INT4 | 2×B65 |", proc_compact.stdout)

            proc_full = _run_cli(["--run", str(run_dir), "--md-row", "--format", "full"])
            self.assertEqual(proc_full.returncode, 0, proc_full.stderr)
            self.assertIn("| 2026-12-28 | Sample-Model-32B | INT4（KV FP16） |", proc_full.stdout)

    def test_valid_run_without_optional_identity_and_parity(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-no-identity"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertIn("# Sample-Model 测速表 — 未注明", proc.stdout)
            self.assertIn("`unmeasured`", proc.stdout)

    def test_existing_repo_run_without_identity_succeeds(self):
        run_dir = ROOT / "results" / "20261223-dsv41-xeserve-v0190-hostgb80"
        self.assertTrue(run_dir.is_dir())
        self.assertFalse((run_dir / "identity.json").exists())

        proc = _run_cli(["--run", str(run_dir)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertIn("测速表", proc.stdout)

    def test_missing_run_dir_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            proc = _run_cli(["--run", str(missing)])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertIn(str(missing), proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_run_path_is_regular_file_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            not_a_dir = Path(td) / "results.json"
            not_a_dir.write_text(json.dumps(_sample_results()), encoding="utf-8")

            proc = _run_cli(["--run", str(not_a_dir)])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertIn(str(not_a_dir), proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_missing_results_json_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "empty-run"
            run_dir.mkdir()
            (run_dir / "identity.json").write_text(
                json.dumps(_sample_identity()), encoding="utf-8"
            )

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertIn("results.json", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_malformed_results_json_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "bad-json"
            run_dir.mkdir()
            results_path = run_dir / "results.json"
            results_path.write_text("{not valid json", encoding="utf-8")

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertIn(str(results_path), proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_non_object_results_json_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "array-json"
            run_dir.mkdir()
            results_path = run_dir / "results.json"
            results_path.write_text("[1, 2, 3]\n", encoding="utf-8")

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(proc.stdout, "")
            self.assertIn("error:", proc.stderr.lower())
            self.assertIn(str(results_path), proc.stderr)
            self.assertIn("JSON object", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_malformed_optional_identity_or_parity_fails_cleanly(self):
        for filename, content in (
            ("identity.json", "{broken"),
            ("identity.json", '["not-a-dict"]'),
            ("parity-summary.json", "{broken"),
            ("parity-summary.json", "123"),
        ):
            with self.subTest(filename=filename, content=content):
                with tempfile.TemporaryDirectory() as td:
                    run_dir = Path(td) / "bad-optional"
                    run_dir.mkdir()
                    (run_dir / "results.json").write_text(
                        json.dumps(_sample_results()), encoding="utf-8"
                    )
                    bad_path = run_dir / filename
                    bad_path.write_text(content, encoding="utf-8")

                    proc = _run_cli(["--run", str(run_dir)])
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("error:", proc.stderr.lower())
                    self.assertIn(str(bad_path), proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)

    def test_out_creates_missing_parent_directories(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-valid"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )
            out_file = Path(td) / "nested" / "sub" / "dir" / "tables.md"
            self.assertFalse(out_file.parent.exists())

            proc = _run_cli(["--run", str(run_dir), "--out", str(out_file)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertTrue(out_file.is_file())
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("# Sample-Model 测速表 — 未注明", content)
            self.assertIn("wrote", proc.stdout)

    def test_out_bare_filename_in_cwd(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-valid"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )

            proc = _run_cli(["--run", str(run_dir), "--out", "tables.md"], cwd=td)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            out_file = Path(td) / "tables.md"
            self.assertTrue(out_file.is_file())
            self.assertIn("# Sample-Model 测速表 — 未注明", out_file.read_text(encoding="utf-8"))

    def test_out_pointing_to_directory_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-valid"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )
            existing_dir = Path(td) / "existing-dir"
            existing_dir.mkdir()

            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                rc = compile_report.main(["--run", str(run_dir), "--out", str(existing_dir)])
            self.assertEqual(rc, 1)
            self.assertIn("error:", stderr_buf.getvalue().lower())
            self.assertNotIn("Traceback", stderr_buf.getvalue())

    def test_load_json_required_and_optional_contract(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.json"
            self.assertEqual(compile_report.load_json(missing), {})
            with self.assertRaises(FileNotFoundError):
                compile_report.load_json(missing, required=True)

            bad = Path(td) / "bad.json"
            bad.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                compile_report.load_json(bad)
            self.assertIn(str(bad), str(ctx.exception))

    def test_null_nested_json_fields_render_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-nulls"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps({
                    "schema": 1,
                    "model": "Null-Safe-Model",
                    "suites": None,
                }),
                encoding="utf-8",
            )
            (run_dir / "identity.json").write_text(
                json.dumps({
                    "hardware": None,
                    "engine": None,
                    "model": None,
                    "quant_disclosure": None,
                    "runtime": None,
                    "protocol": None,
                }),
                encoding="utf-8",
            )
            (run_dir / "parity-summary.json").write_text(
                json.dumps({"spec_parity": None}),
                encoding="utf-8",
            )

            proc = _run_cli(["--run", str(run_dir)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertIn("# Null-Safe-Model 测速表 — 未注明", proc.stdout)
            self.assertIn("`unmeasured`", proc.stdout)

    def test_null_speed_and_cell_median_fields_render_cleanly(self):
        for results_payload in (
            {"model": "M", "suites": {"speed": None}},
            {"model": "M", "suites": {"speed": {"cells": None}}},
            {"model": "M", "suites": {"speed": {"cells": {"p0_reasoning_g1024": None}}}},
            {"model": "M", "suites": {"speed": {"cells": {"p0_reasoning_g1024": {"median": None}}}}},
            {"model": "M", "cells": None},
        ):
            with self.subTest(payload=results_payload):
                with tempfile.TemporaryDirectory() as td:
                    run_dir = Path(td) / "run-null-cells"
                    run_dir.mkdir()
                    (run_dir / "results.json").write_text(
                        json.dumps(results_payload), encoding="utf-8"
                    )
                    proc = _run_cli(["--run", str(run_dir)])
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stderr, "")

    def test_non_dict_nested_fields_fail_cleanly(self):
        cases = [
            ("results.json", {"suites": []}, {}),
            ("results.json", {"suites": {"speed": "bad"}}, {}),
            ("results.json", {"suites": {"speed": {"cells": []}}}, {}),
            ("results.json", {"suites": {"speed": {"cells": {"p0": "bad"}}}}, {}),
            ("results.json", {"suites": {"speed": {"cells": {"p0": {"median": 123}}}}}, {}),
            ("identity.json", _sample_results(), {"hardware": []}),
            ("identity.json", _sample_results(), {"protocol": "bad"}),
            ("parity-summary.json", _sample_results(), {"spec_parity": "pass"}),
        ]
        for target_file, results_payload, extra_payload in cases:
            with self.subTest(target=target_file, extra=extra_payload):
                with tempfile.TemporaryDirectory() as td:
                    run_dir = Path(td) / "run-bad-nested"
                    run_dir.mkdir()
                    (run_dir / "results.json").write_text(
                        json.dumps(results_payload), encoding="utf-8"
                    )
                    if target_file != "results.json":
                        (run_dir / target_file).write_text(
                            json.dumps(extra_payload), encoding="utf-8"
                        )
                    proc = _run_cli(["--run", str(run_dir)])
                    self.assertEqual(proc.returncode, 1)
                    self.assertEqual(proc.stdout, "")
                    self.assertIn("error:", proc.stderr.lower())
                    self.assertNotIn("Traceback", proc.stderr)

    def test_whitespace_only_gpu_model_falls_back_to_gpu(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "run-blank-gpu"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(
                json.dumps(_sample_results()), encoding="utf-8"
            )
            ident = _sample_identity()
            ident["hardware"]["gpu_model"] = "   \t\n  "
            (run_dir / "identity.json").write_text(
                json.dumps(ident), encoding="utf-8"
            )

            proc = _run_cli(["--run", str(run_dir), "--md-row"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertIn("| 2×GPU |", proc.stdout)


if __name__ == "__main__":
    unittest.main()
