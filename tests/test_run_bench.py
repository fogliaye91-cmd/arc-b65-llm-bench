#!/usr/bin/env python3
"""Unit and integration tests for harness/run_bench.py."""

import contextlib
import http.server
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))

import compile_report  # noqa: E402
import run_bench  # noqa: E402


def _unused_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _sse_response(chunks, prompt_tokens=16, completion_tokens=4):
    lines = []
    for piece in chunks:
        payload = {"choices": [{"delta": {"content": piece}, "finish_reason": None}]}
        lines.append(f"data: {json.dumps(payload)}\n\n")
    final_payload = {
        "choices": [{"delta": {}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }
    lines.append(f"data: {json.dumps(final_payload)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


class _MockServer:
    """Thread-backed local HTTP server with programmable handler function."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests = []
        outer = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else {}
                outer.requests.append((self.path, body))
                status, content_type, data = outer.handler_fn(
                    len(outer.requests), self.path, body
                )
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, fmt, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class TestInputValidation(unittest.TestCase):
    def test_build_text_missing_dir_raises_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "does-not-exist"
            with self.assertRaises(ValueError):
                run_bench.build_text(1024, missing)

    def test_build_text_empty_dir_raises_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                run_bench.build_text(1024, td)

    def test_build_text_whitespace_only_md_raises_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "empty.md").write_text("   \n\t\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                run_bench.build_text(1024, td)

    def test_cli_missing_corpus_exits_nonzero_before_http(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            missing = Path(td) / "no-such-corpus"

            def _should_not_be_called(n, path, body):
                return 200, "application/json", b"{}"

            with _MockServer(_should_not_be_called) as srv:
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "harness" / "run_bench.py"),
                        "--url", srv.url,
                        "--model", "test-model",
                        "--suite", "speed",
                        "--corpus", str(missing),
                        "--out", str(out_dir),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("error:", proc.stderr.lower())
                self.assertNotIn("Traceback", proc.stderr)
                self.assertEqual(len(srv.requests), 0)

    def test_cli_corrupt_results_json_exits_nonzero_and_leaves_file_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            results_path = out_dir / "results.json"
            corrupt_content = "{not valid json!!!"
            results_path.write_text(corrupt_content, encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--model", "test-model",
                    "--suite", "quality",
                    "--out", str(out_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("error:", proc.stderr.lower())
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(results_path.read_text(encoding="utf-8"), corrupt_content)

    def test_cli_non_object_results_json_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            results_path = out_dir / "results.json"
            results_path.write_text("[1, 2, 3]\n", encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--model", "test-model",
                    "--suite", "quality",
                    "--out", str(out_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("JSON object", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(results_path.read_text(encoding="utf-8"), "[1, 2, 3]\n")

    def test_missing_or_malformed_fixture_exits_nonzero_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            bad_fixtures = Path(td) / "fixtures"
            bad_fixtures.mkdir()
            (bad_fixtures / "parity-prompts.json").write_text("{bad json", encoding="utf-8")
            out_dir = Path(td) / "out"

            with mock.patch.object(run_bench, "FIXTURES", bad_fixtures):
                stderr_buf = io.StringIO()
                with contextlib.redirect_stderr(stderr_buf):
                    rc_missing = run_bench.main([
                        "--model", "m",
                        "--suite", "sanity",
                        "--out", str(out_dir),
                    ])
                self.assertEqual(rc_missing, 1)
                self.assertIn("error:", stderr_buf.getvalue().lower())

                stderr_buf2 = io.StringIO()
                with contextlib.redirect_stderr(stderr_buf2):
                    rc_bad = run_bench.main([
                        "--model", "m",
                        "--suite", "parity",
                        "--out", str(out_dir),
                    ])
                self.assertEqual(rc_bad, 1)
                self.assertIn("error:", stderr_buf2.getvalue().lower())

    def test_cli_unknown_or_empty_cells_exits_nonzero_and_preserves_results_json(self):
        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "corpus"
            corpus.mkdir()
            (corpus / "doc.md").write_text("benchmark corpus text " * 200, encoding="utf-8")
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            results_path = out_dir / "results.json"
            original = json.dumps(
                {"schema": 1, "suites": {"speed": {"cells": {"p0_code_g1024": {"n": 1}}}}}
            )
            results_path.write_text(original, encoding="utf-8")

            def _should_not_be_called(n, path, body):
                return 200, "text/event-stream", _sse_response(["ok"])

            with _MockServer(_should_not_be_called) as srv:
                for bad_cells in ("nonexistent_cell", "p0_code_g1024,typo_cell", ",", "   ", "p0_code_g1024,"):
                    with self.subTest(cells=bad_cells):
                        proc = subprocess.run(
                            [
                                sys.executable,
                                str(ROOT / "harness" / "run_bench.py"),
                                "--url", srv.url,
                                "--model", "test-model",
                                "--suite", "speed",
                                "--tier", "A",
                                "--cells", bad_cells,
                                "--corpus", str(corpus),
                                "--out", str(out_dir),
                            ],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        self.assertEqual(proc.returncode, 1)
                        self.assertIn("error:", proc.stderr.lower())
                        self.assertNotIn("Traceback", proc.stderr)
                        self.assertEqual(results_path.read_text(encoding="utf-8"), original)
                self.assertEqual(len(srv.requests), 0)

    def test_cli_cells_trims_whitespace_and_runs_selected_cells(self):
        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "corpus"
            corpus.mkdir()
            (corpus / "doc.md").write_text("benchmark corpus text " * 200, encoding="utf-8")
            out_dir = Path(td) / "out"

            def _handler(req_num, path, body):
                return 200, "text/event-stream", _sse_response(
                    ["tok1", " tok2"], prompt_tokens=16, completion_tokens=8
                )

            with _MockServer(_handler) as srv:
                stdout_buf = io.StringIO()
                stderr_buf = io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "speed",
                        "--tier", "A",
                        "--cells", " p0_code_g1024 , p0_reasoning_g1024 ",
                        "--n", "1",
                        "--corpus", str(corpus),
                        "--retries", "0",
                        "--retry-backoff", "0",
                        "--out", str(out_dir),
                    ])
            self.assertEqual(rc, 0, stderr_buf.getvalue())
            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(
                set(data["suites"]["speed"]["cells"].keys()),
                {"p0_code_g1024", "p0_reasoning_g1024"},
            )

    def test_cli_non_positive_n_and_parity_items_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "should_not_exist"
            for flag, bad_val, suite in (
                ("--n", "0", "speed"),
                ("--n", "-3", "speed"),
                ("--parity-items", "0", "parity"),
                ("--parity-items", "-2", "parity"),
            ):
                with self.subTest(flag=flag, val=bad_val):
                    proc = subprocess.run(
                        [
                            sys.executable,
                            str(ROOT / "harness" / "run_bench.py"),
                            "--model", "test-model",
                            "--suite", suite,
                            flag, bad_val,
                            "--out", str(out_dir),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("error:", proc.stderr.lower())
                    self.assertIn(flag, proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertFalse(out_dir.exists())

    def test_cli_file_backed_out_path_exits_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td) / "not_a_dir"
            blocker.write_text("keep me", encoding="utf-8")

            for out_path in (blocker, blocker / "nested"):
                with self.subTest(out_path=str(out_path)):
                    proc = subprocess.run(
                        [
                            sys.executable,
                            str(ROOT / "harness" / "run_bench.py"),
                            "--model", "test-model",
                            "--suite", "quality",
                            "--out", str(out_path),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 1)
                    self.assertIn("error:", proc.stderr.lower())
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertEqual(blocker.read_text(encoding="utf-8"), "keep me")

    def test_non_utf8_http_200_recorded_as_item_error_in_sanity_quality_parity(self):
        def _bad_utf8_handler(req_num, path, body):
            return 200, "application/json", b"\xff\xfe\xfd"

        with tempfile.TemporaryDirectory() as td:
            with _MockServer(_bad_utf8_handler) as srv:
                # Parity
                out_p = Path(td) / "out_parity"
                stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc_p = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "parity",
                        "--parity-items", "2",
                        "--retries", "0",
                        "--retry-backoff", "0",
                        "--out", str(out_p),
                    ])
                self.assertEqual(rc_p, 1)
                self.assertNotIn("Traceback", stderr_buf.getvalue())
                p_items = json.loads((out_p / "results.json").read_text(encoding="utf-8"))[
                    "suites"]["parity"]["cells"]["parity"]["items"]
                self.assertEqual(len(p_items), 2)
                for item in p_items:
                    self.assertIsNone(item["output_sha256"])
                    self.assertIn("UnicodeDecodeError", item["error"])

                # Quality
                out_q = Path(td) / "out_quality"
                stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc_q = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "quality",
                        "--retries", "0",
                        "--retry-backoff", "0",
                        "--out", str(out_q),
                    ])
                self.assertEqual(rc_q, 1)
                self.assertNotIn("Traceback", stderr_buf.getvalue())
                q_items = json.loads((out_q / "results.json").read_text(encoding="utf-8"))[
                    "suites"]["quality"]["cells"]["battery"]["items"]
                self.assertEqual(len(q_items), len(run_bench.QUALITY_ITEMS))
                for item in q_items:
                    self.assertFalse(item["passed_strict"])
                    self.assertIn("UnicodeDecodeError", item["error"])

                # Sanity
                out_s = Path(td) / "out_sanity"
                stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc_s = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "sanity",
                        "--retries", "0",
                        "--retry-backoff", "0",
                        "--out", str(out_s),
                    ])
                self.assertEqual(rc_s, 1)
                self.assertNotIn("Traceback", stderr_buf.getvalue())
                s_items = json.loads((out_s / "results.json").read_text(encoding="utf-8"))[
                    "suites"]["sanity"]["cells"]["sanity"]["items"]
                self.assertEqual(len(s_items), 12)
                for item in s_items:
                    self.assertFalse(item["passed"])
                    self.assertIn("UnicodeDecodeError", item["reason"])


class TestRetriesAndHttp(unittest.TestCase):
    def test_http_json_retries_transient_503_then_succeeds(self):
        def _handler(req_num, path, body):
            if req_num == 1:
                return 503, "application/json", b'{"error":"busy"}'
            return 200, "application/json", json.dumps(
                {"choices": [{"message": {"content": "3973"}}]}
            ).encode("utf-8")

        with _MockServer(_handler) as srv:
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                res = run_bench.http_json(
                    srv.url + "/chat/completions",
                    {"model": "m"},
                    "",
                    retries=2,
                    retry_backoff=0.01,
                )
            self.assertEqual(res["choices"][0]["message"]["content"], "3973")
            self.assertEqual(len(srv.requests), 2)

    def test_stream_chat_retries_transient_503_then_succeeds(self):
        def _handler(req_num, path, body):
            if req_num == 1:
                return 503, "text/plain", b"service unavailable"
            return 200, "text/event-stream", _sse_response(["hello", " world"])

        with _MockServer(_handler) as srv:
            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                res = run_bench.stream_chat(
                    srv.url + "/chat/completions",
                    {"model": "m"},
                    "",
                    retries=2,
                    retry_backoff=0.01,
                )
            self.assertEqual(res["text"], "hello world")
            self.assertEqual(res["usage"]["completion_tokens"], 4)
            self.assertEqual(len(srv.requests), 2)

    def test_non_retryable_4xx_fails_immediately(self):
        def _handler(req_num, path, body):
            return 401, "application/json", b'{"error":"unauthorized"}'

        with _MockServer(_handler) as srv:
            with mock.patch("time.sleep") as mock_sleep:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    run_bench.http_json(
                        srv.url + "/chat/completions",
                        {"model": "m"},
                        "",
                        retries=3,
                        retry_backoff=1.0,
                    )
            self.assertEqual(ctx.exception.code, 401)
            self.assertEqual(len(srv.requests), 1)
            mock_sleep.assert_not_called()


class TestSuitesAndCheckpoints(unittest.TestCase):
    def test_unreachable_endpoint_quality_parity_speed_save_and_exit_nonzero(self):
        dead_url = f"http://127.0.0.1:{_unused_port()}/v1"

        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "corpus"
            corpus.mkdir()
            (corpus / "doc.md").write_text("benchmark corpus text " * 200, encoding="utf-8")

            # Quality suite
            out_q = Path(td) / "out_quality"
            proc_q = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--url", dead_url,
                    "--model", "m",
                    "--suite", "quality",
                    "--retries", "0",
                    "--retry-backoff", "0",
                    "--out", str(out_q),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_q.returncode, 0)
            self.assertNotIn("Traceback", proc_q.stderr)
            q_data = json.loads((out_q / "results.json").read_text(encoding="utf-8"))
            q_items = q_data["suites"]["quality"]["cells"]["battery"]["items"]
            self.assertEqual(len(q_items), len(run_bench.QUALITY_ITEMS))
            for item in q_items:
                self.assertFalse(item["passed_strict"])
                self.assertFalse(item["passed_semantic"])
                self.assertEqual(item["answer"], "")
                self.assertTrue(item["error"])

            # Parity suite
            out_p = Path(td) / "out_parity"
            proc_p = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--url", dead_url,
                    "--model", "m",
                    "--suite", "parity",
                    "--parity-items", "3",
                    "--retries", "0",
                    "--retry-backoff", "0",
                    "--out", str(out_p),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_p.returncode, 0)
            self.assertNotIn("Traceback", proc_p.stderr)
            p_data = json.loads((out_p / "results.json").read_text(encoding="utf-8"))
            p_items = p_data["suites"]["parity"]["cells"]["parity"]["items"]
            self.assertEqual(len(p_items), 3)
            for item in p_items:
                self.assertIsNone(item["output_sha256"])
                self.assertEqual(item["answer"], "")
                self.assertTrue(item["error"])

            # Speed suite
            out_s = Path(td) / "out_speed"
            proc_s = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--url", dead_url,
                    "--model", "m",
                    "--suite", "speed",
                    "--tier", "A",
                    "--cells", "p0_code_g1024",
                    "--n", "2",
                    "--corpus", str(corpus),
                    "--retries", "0",
                    "--retry-backoff", "0",
                    "--out", str(out_s),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_s.returncode, 0)
            self.assertNotIn("Traceback", proc_s.stderr)
            s_data = json.loads((out_s / "results.json").read_text(encoding="utf-8"))
            cell = s_data["suites"]["speed"]["cells"]["p0_code_g1024"]
            self.assertEqual(cell["n_valid"], 0)
            self.assertEqual(len(cell["runs"]), 2)
            for r in cell["runs"]:
                self.assertTrue(r["error"])
            self.assertIsNone(cell["median"]["ttft_s"])

    def test_run_cell_warmup_warning_and_failed_run_excluded_from_median(self):
        # req 1 (warmup): 400 error -> logged as warning, remaining runs continue
        # req 2 (run 1): success
        # req 3 (run 2): 400 error -> recorded with "error", excluded from median
        # req 4 (run 3): success
        def _handler(req_num, path, body):
            if req_num in (1, 3):
                return 400, "application/json", b'{"error":"bad request"}'
            return 200, "text/event-stream", _sse_response(
                ["tok1", "tok2", "tok3"], prompt_tokens=20, completion_tokens=10
            )

        with _MockServer(_handler) as srv:
            stderr_buf = io.StringIO()
            stdout_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf), contextlib.redirect_stdout(stdout_buf):
                cell = run_bench.run_cell(
                    "p0_code_g1024",
                    "prompt",
                    64,
                    3,
                    "",
                    srv.url,
                    "m",
                    retries=0,
                    retry_backoff=0.0,
                )
            self.assertIn("warmup WARNING", stderr_buf.getvalue())
            self.assertEqual(cell["n"], 3)
            self.assertEqual(cell["n_valid"], 2)
            self.assertEqual(cell["n_short"], 0)
            self.assertEqual(cell["n_error"], 1)
            self.assertTrue(cell["warmup_error"])
            self.assertEqual(len(cell["runs"]), 3)
            self.assertIn("error", cell["runs"][1])
            self.assertEqual(cell["median"]["prompt_tokens"], 20)
            self.assertEqual(cell["median"]["completion_tokens"], 10)

    def test_interrupt_after_first_cell_preserves_valid_checkpoint_and_compile_report(self):
        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "corpus"
            corpus.mkdir()
            (corpus / "doc.md").write_text("technical notes " * 500, encoding="utf-8")
            out_dir = Path(td) / "run1"

            def _handler(req_num, path, body):
                return 200, "text/event-stream", _sse_response(
                    ["first", " second"], prompt_tokens=32, completion_tokens=16
                )

            real_run_cell = run_bench.run_cell
            calls = {"count": 0}

            def _interrupt_on_second_cell(*args, **kwargs):
                calls["count"] += 1
                if calls["count"] == 2:
                    raise KeyboardInterrupt()
                return real_run_cell(*args, **kwargs)

            with _MockServer(_handler) as srv:
                with mock.patch.object(run_bench, "run_cell", side_effect=_interrupt_on_second_cell):
                    stdout_buf = io.StringIO()
                    stderr_buf = io.StringIO()
                    with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                        rc = run_bench.main([
                            "--url", srv.url,
                            "--model", "test-model",
                            "--suite", "speed",
                            "--tier", "A",
                            "--cells", "p0_code_g1024,p0_reasoning_g1024",
                            "--n", "1",
                            "--corpus", str(corpus),
                            "--retries", "0",
                            "--retry-backoff", "0",
                            "--out", str(out_dir),
                        ])

            self.assertEqual(rc, 130)
            results_path = out_dir / "results.json"
            self.assertTrue(results_path.exists())
            data = json.loads(results_path.read_text(encoding="utf-8"))
            self.assertIn("p0_code_g1024", data["suites"]["speed"]["cells"])
            self.assertNotIn("p0_reasoning_g1024", data["suites"]["speed"]["cells"])
            # Ensure no stray temp files remain
            leftovers = [p for p in out_dir.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

            # Verify compile_report.py parses the checkpointed results.json cleanly
            text, row, compact = compile_report.render(out_dir)
            self.assertIn("p0_code_g1024", text)
            self.assertEqual(row["模型名称"], "test-model")
            self.assertEqual(compact["模型"], "test-model")

    def test_malformed_json_and_shape_errors_isolated_in_quality_and_parity(self):
        def _handler(req_num, path, body):
            if req_num == 1:
                return 200, "application/json", b"not-json"
            if req_num == 2:
                return 200, "application/json", b'{"choices": []}'
            return 200, "application/json", json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}
            ).encode("utf-8")

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            with _MockServer(_handler) as srv:
                stdout_buf = io.StringIO()
                stderr_buf = io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "parity",
                        "--parity-items", "3",
                        "--retries", "0",
                        "--retry-backoff", "0",
                        "--out", str(out_dir),
                    ])
            self.assertEqual(rc, 1)
            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            items = data["suites"]["parity"]["cells"]["parity"]["items"]
            self.assertEqual(len(items), 3)
            self.assertIsNone(items[0]["output_sha256"])
            self.assertIn("JSONDecodeError", items[0]["error"])
            self.assertIsNone(items[1]["output_sha256"])
            self.assertIn("IndexError", items[1]["error"])
            self.assertIsNotNone(items[2]["output_sha256"])
            self.assertEqual(items[2]["answer"], "ok")

    def test_keyboard_interrupt_mid_quality_saves_partial_items(self):
        calls = {"n": 0}

        def _fake_http_json(url, body, key, **kwargs):
            calls["n"] += 1
            if calls["n"] == 3:
                raise KeyboardInterrupt()
            return {"choices": [{"message": {"content": "3973"}}]}

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            with mock.patch.object(run_bench, "http_json", side_effect=_fake_http_json):
                stdout_buf = io.StringIO()
                stderr_buf = io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc = run_bench.main([
                        "--model", "m",
                        "--suite", "quality",
                        "--out", str(out_dir),
                    ])
            self.assertEqual(rc, 130)
            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            items = data["suites"]["quality"]["cells"]["battery"]["items"]
            self.assertEqual(len(items), 2)
            self.assertTrue(items[0]["passed_strict"])

    def test_transient_503_recovers_and_exits_zero(self):
        def _handler(req_num, path, body):
            if req_num == 1:
                return 503, "text/plain", b"overloaded"
            return 200, "text/event-stream", _sse_response(
                ["hello", " world"], prompt_tokens=24, completion_tokens=12
            )

        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "corpus"
            corpus.mkdir()
            (corpus / "doc.md").write_text("sample corpus content " * 200, encoding="utf-8")
            out_dir = Path(td) / "out"
            with _MockServer(_handler) as srv:
                stdout_buf = io.StringIO()
                stderr_buf = io.StringIO()
                with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                    rc = run_bench.main([
                        "--url", srv.url,
                        "--model", "m",
                        "--suite", "speed",
                        "--tier", "A",
                        "--cells", "p0_code_g1024",
                        "--n", "1",
                        "--corpus", str(corpus),
                        "--retries", "2",
                        "--retry-backoff", "0.01",
                        "--out", str(out_dir),
                    ])
            self.assertEqual(rc, 0)
            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            cell = data["suites"]["speed"]["cells"]["p0_code_g1024"]
            self.assertEqual(cell["n_valid"], 1)
            self.assertNotIn("n_error", cell)
            self.assertNotIn("warmup_error", cell)
            self.assertEqual(cell["median"]["prompt_tokens"], 24)


CANARY_TOKEN = "CANARY_TEST_TOKEN_9f8e7d"


class _ThreadedHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _start_server(handler_cls, host="127.0.0.1"):
    server = _ThreadedHTTPServer((host, 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


class TestUrlValidation(unittest.TestCase):
    def test_accepts_http_and_https(self):
        for url in (
            "http://127.0.0.1:8000/v1",
            "https://api.example.com/v1",
            "HTTP://EXAMPLE.COM:80/v1",
            "https://[::1]:8443/v1",
        ):
            parsed = run_bench.validate_url(url)
            self.assertIn(parsed.scheme.lower(), ("http", "https"))

    def test_rejects_non_http_and_malformed_urls(self):
        for bad_url in (
            "file:///etc/passwd",
            "FILE:///etc/passwd",
            "ftp://example.com/v1",
            "javascript:alert(1)",
            "",
            "http:///no-hostname",
            "https://",
            "http://example.com:99999/v1",
            "127.0.0.1:8000/v1",
        ):
            with self.subTest(url=bad_url):
                with self.assertRaises(ValueError):
                    run_bench.validate_url(bad_url)

    def test_http_json_and_stream_chat_reject_file_url(self):
        with self.assertRaises(ValueError):
            run_bench.http_json("file:///etc/passwd", {"hello": "world"}, CANARY_TOKEN)
        with self.assertRaises(ValueError):
            run_bench.stream_chat("file:///etc/passwd", {"hello": "world"}, CANARY_TOKEN)

    def test_cli_rejects_invalid_url_flag_and_env(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "should_not_exist"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--url",
                    "file:///etc/passwd",
                    "--model",
                    "test-model",
                    "--suite",
                    "quality",
                    "--out",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("invalid --url", proc.stderr)
            self.assertFalse(out_dir.exists())

            env = dict(os.environ)
            env["BENCH_URL"] = "ftp://example.com/v1"
            proc_env = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "harness" / "run_bench.py"),
                    "--model",
                    "test-model",
                    "--suite",
                    "quality",
                    "--out",
                    str(out_dir),
                ],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertNotEqual(proc_env.returncode, 0)
            self.assertIn("invalid --url", proc_env.stderr)
            self.assertFalse(out_dir.exists())


class TestSafeRedirectHandlerUnit(unittest.TestCase):
    def _make_req(self, url):
        return urllib.request.Request(
            url,
            data=b"{}",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {CANARY_TOKEN}",
                "Proxy-Authorization": f"Basic {CANARY_TOKEN}",
            },
        )

    def test_strips_credentials_on_https_to_http_downgrade(self):
        handler = run_bench.SafeRedirectHandler()
        req = self._make_req("https://api.example.com/v1/chat/completions")
        new_req = handler.redirect_request(
            req, None, 302, "Found", {}, "http://api.example.com/v1/chat/completions"
        )
        self.assertIsNotNone(new_req)
        self.assertIsNone(new_req.get_header("Authorization"))
        self.assertIsNone(new_req.get_header("Proxy-authorization"))

    def test_strips_credentials_on_http_to_https_scheme_change(self):
        handler = run_bench.SafeRedirectHandler()
        req = self._make_req("http://api.example.com/v1/chat/completions")
        new_req = handler.redirect_request(
            req, None, 302, "Found", {}, "https://api.example.com/v1/chat/completions"
        )
        self.assertIsNotNone(new_req)
        self.assertIsNone(new_req.get_header("Authorization"))
        self.assertIsNone(new_req.get_header("Proxy-authorization"))

    def test_strips_credentials_on_port_change(self):
        handler = run_bench.SafeRedirectHandler()
        req = self._make_req("https://api.example.com:8443/v1/chat/completions")
        new_req = handler.redirect_request(
            req, None, 302, "Found", {}, "https://api.example.com/v1/chat/completions"
        )
        self.assertIsNotNone(new_req)
        self.assertIsNone(new_req.get_header("Authorization"))
        self.assertIsNone(new_req.get_header("Proxy-authorization"))

    def test_preserves_credentials_on_same_origin_with_normalized_host_and_port(self):
        handler = run_bench.SafeRedirectHandler()
        for src, dst in (
            ("https://API.Example.COM:443/v1/old", "https://api.example.com/v1/new"),
            ("http://API.Example.COM:80/v1/old", "http://api.example.com/v1/new"),
            ("http://api.example.com:8000/v1/old", "/v1/new"),
        ):
            with self.subTest(src=src, dst=dst):
                req = self._make_req(src)
                new_req = handler.redirect_request(req, None, 302, "Found", {}, dst)
                self.assertIsNotNone(new_req)
                self.assertEqual(new_req.get_header("Authorization"), f"Bearer {CANARY_TOKEN}")

    def test_rejects_non_http_redirect_targets(self):
        handler = run_bench.SafeRedirectHandler()
        req = self._make_req("http://api.example.com/v1/chat/completions")
        for bad_target in ("file:///etc/passwd", "ftp://example.com/file", "http:///nohost"):
            with self.subTest(target=bad_target):
                with self.assertRaises(urllib.error.HTTPError):
                    handler.redirect_request(req, None, 302, "Found", {}, bad_target)


class TestRedirectServers(unittest.TestCase):
    def setUp(self):
        self.state = {
            "redirect_code": 302,
            "redirect_location": None,
            "origin_hits": [],
            "target_hits": [],
        }
        state = self.state

        class TargetHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def _respond(self):
                state["target_hits"].append(
                    (self.command, self.path, self.headers.get("Authorization"))
                )
                if self.path.endswith("/stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    chunk = {
                        "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                    }
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")
                else:
                    payload = json.dumps({"ok": True}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

            def do_GET(self):
                self._respond()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                if length:
                    self.rfile.read(length)
                self._respond()

        class OriginHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def _handle(self):
                state["origin_hits"].append(
                    (self.command, self.path, self.headers.get("Authorization"))
                )
                if self.path.startswith("/direct"):
                    if self.path.endswith("/stream"):
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.end_headers()
                        chunk = {
                            "choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 5, "completion_tokens": 2},
                        }
                        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                        self.wfile.write(b"data: [DONE]\n\n")
                    else:
                        payload = json.dumps({"direct": True}).encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                    return

                self.send_response(state["redirect_code"])
                self.send_header("Location", state["redirect_location"])
                self.end_headers()

            def do_GET(self):
                self._handle()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                if length:
                    self.rfile.read(length)
                self._handle()

        self.target_srv, _ = _start_server(TargetHandler, host="127.0.0.1")
        self.origin_srv, _ = _start_server(OriginHandler, host="127.0.0.1")
        self.target_port = self.target_srv.server_address[1]
        self.origin_port = self.origin_srv.server_address[1]

    def tearDown(self):
        self.origin_srv.shutdown()
        self.origin_srv.server_close()
        self.target_srv.shutdown()
        self.target_srv.server_close()

    def test_cross_origin_redirects_strip_authorization_for_http_json_and_stream_chat(self):
        for code in (301, 302, 303):
            with self.subTest(code=code):
                self.state["origin_hits"].clear()
                self.state["target_hits"].clear()
                self.state["redirect_code"] = code

                # http_json cross-origin redirect (different port + localhost -> 127.0.0.1)
                self.state["redirect_location"] = (
                    f"http://127.0.0.1:{self.target_port}/v1/chat/completions"
                )
                resp = run_bench.http_json(
                    f"http://localhost:{self.origin_port}/v1/chat/completions",
                    {"model": "m"},
                    CANARY_TOKEN,
                )
                self.assertEqual(resp, {"ok": True})

                # stream_chat cross-origin redirect
                self.state["redirect_location"] = (
                    f"http://127.0.0.1:{self.target_port}/v1/stream"
                )
                stream_resp = run_bench.stream_chat(
                    f"http://localhost:{self.origin_port}/v1/stream",
                    {"model": "m"},
                    CANARY_TOKEN,
                )
                self.assertEqual(stream_resp["text"], "ok")

                self.assertEqual(len(self.state["origin_hits"]), 2)
                for _, _, auth in self.state["origin_hits"]:
                    self.assertEqual(auth, f"Bearer {CANARY_TOKEN}")

                self.assertEqual(len(self.state["target_hits"]), 2)
                for _, _, auth in self.state["target_hits"]:
                    self.assertIsNone(auth)

    def test_same_origin_direct_and_redirect_preserve_authorization(self):
        # Direct same-origin requests
        resp = run_bench.http_json(
            f"http://127.0.0.1:{self.origin_port}/direct/json",
            {"model": "m"},
            CANARY_TOKEN,
        )
        self.assertEqual(resp, {"direct": True})

        stream_resp = run_bench.stream_chat(
            f"http://127.0.0.1:{self.origin_port}/direct/stream",
            {"model": "m"},
            CANARY_TOKEN,
        )
        self.assertEqual(stream_resp["text"], "ok")

        # Same-origin path redirect
        self.state["origin_hits"].clear()
        self.state["redirect_code"] = 302
        self.state["redirect_location"] = "/direct/json"
        resp_redir = run_bench.http_json(
            f"http://127.0.0.1:{self.origin_port}/old/json",
            {"model": "m"},
            CANARY_TOKEN,
        )
        self.assertEqual(resp_redir, {"direct": True})
        self.assertEqual(len(self.state["origin_hits"]), 2)
        for _, _, auth in self.state["origin_hits"]:
            self.assertEqual(auth, f"Bearer {CANARY_TOKEN}")

    def test_redirect_to_non_http_scheme_is_rejected(self):
        for bad_loc in ("file:///etc/passwd", "ftp://127.0.0.1/secret"):
            with self.subTest(location=bad_loc):
                self.state["redirect_code"] = 302
                self.state["redirect_location"] = bad_loc
                with self.assertRaises(urllib.error.HTTPError):
                    run_bench.http_json(
                        f"http://127.0.0.1:{self.origin_port}/v1/chat/completions",
                        {"model": "m"},
                        CANARY_TOKEN,
                    )



class TestCliCredentialAndCleartextHttpGuard(unittest.TestCase):
    def test_validate_url_blocks_non_loopback_http_with_key(self):
        run_bench.validate_url("https://api.example.com/v1", key="secret")
        run_bench.validate_url("http://127.0.0.1:8000/v1", key="secret")
        run_bench.validate_url("http://localhost:8000/v1", key="secret")
        run_bench.validate_url("http://[::1]:8000/v1", key="secret")
        run_bench.validate_url("http://example.com/v1", key="")
        run_bench.validate_url("http://example.com/v1", key="secret", allow_insecure_http=True)
        for bad in ("http://example.com/v1", "http://198.51.100.10:8000/v1", "http://[::2]:8000/v1"):
            with self.assertRaises(ValueError):
                run_bench.validate_url(bad, key="secret")

    def test_http_helpers_block_non_loopback_http_before_open(self):
        with mock.patch.object(run_bench._OPENER, "open") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.http_json("http://example.com/v1/chat/completions", {"model": "m"}, "secret")
            with self.assertRaises(ValueError):
                run_bench.stream_chat("http://example.com/v1/chat/completions", {"model": "m"}, "secret")
            mock_open.assert_not_called()

    def test_cli_rejects_api_key_flag_and_accepts_api_key_file(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            key_file = Path(td) / "api.key"
            key_file.write_text("file-secret-123\n", encoding="utf-8")
            seen_auth = []

            def _handler(req_num, path, body):
                return 200, "application/json", json.dumps(
                    {"choices": [{"message": {"content": "42"}}]}
                ).encode("utf-8")

            with _MockServer(_handler) as srv:
                # Reject --api-key (allow_abbrev=False prevents matching --api-key-file)
                proc_bad = subprocess.run(
                    [sys.executable, str(ROOT / "harness" / "run_bench.py"),
                     "--url", srv.url, "--model", "m", "--suite", "quality",
                     "--api-key", "leaked", "--out", str(out_dir)],
                    capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(proc_bad.returncode, 0)
                self.assertIn("unrecognized arguments: --api-key", proc_bad.stderr)
                self.assertEqual(len(srv.requests), 0)

                # Reject non-loopback http:// with BENCH_API_KEY unless --allow-insecure-http
                env = os.environ.copy()
                env["BENCH_API_KEY"] = "env-secret"
                proc_http = subprocess.run(
                    [sys.executable, str(ROOT / "harness" / "run_bench.py"),
                     "--url", "http://example.com/v1", "--model", "m", "--suite", "quality",
                     "--out", str(out_dir)],
                    env=env, capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(proc_http.returncode, 0)
                self.assertIn("cleartext http://", proc_http.stderr)

                # Missing --api-key-file fails cleanly
                proc_miss = subprocess.run(
                    [sys.executable, str(ROOT / "harness" / "run_bench.py"),
                     "--url", srv.url, "--model", "m", "--suite", "quality",
                     "--api-key-file", str(Path(td) / "missing.key"), "--out", str(out_dir)],
                    capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(proc_miss.returncode, 0)
                self.assertIn("failed to read --api-key-file", proc_miss.stderr)
                self.assertEqual(len(srv.requests), 0)


class _KeepAliveMockServer:
    """HTTP/1.1 keep-alive mock server that tracks accepted TCP connections and headers."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests = []
        self.connection_headers = []
        self.tcp_connections = 0
        self._lock = threading.Lock()
        outer = self

        class _CountingServer(http.server.ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

            def get_request(self):
                conn, addr = super().get_request()
                with outer._lock:
                    outer.tcp_connections += 1
                return conn, addr

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else {}
                with outer._lock:
                    outer.requests.append((self.path, body))
                    outer.connection_headers.append(self.headers.get("Connection"))
                    req_num = len(outer.requests)
                result = outer.handler_fn(req_num, self.path, body, self)
                if result is None:
                    # Handler wrote raw response or closed connection manually.
                    return
                status, content_type, data, extra_headers = result
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                close_after = False
                for k, v in (extra_headers or {}).items():
                    self.send_header(k, v)
                    if k.lower() == "connection" and "close" in v.lower():
                        close_after = True
                if not close_after:
                    self.send_header("Connection", "keep-alive")
                self.end_headers()
                if data:
                    self.wfile.write(data)
                self.wfile.flush()
                if close_after:
                    self.close_connection = True

            def log_message(self, fmt, *args):
                pass

        self._server = _CountingServer(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class TestHttpSessionKeepAlive(unittest.TestCase):
    def test_keep_alive_tier_a_and_tier_b_single_tcp_connection_and_nodelay(self):
        def _handler(req_num, path, body, handler):
            if body.get("stream"):
                return 200, "text/event-stream", _sse_response(["tok1", " tok2"], 32, 8), {}
            return 200, "application/json", json.dumps(
                {"choices": [{"message": {"content": "ok"}}]}
            ).encode("utf-8"), {}

        for label, n_stream, n_json in (("tier_a", 16, 42), ("tier_b", 108, 72)):
            with self.subTest(tier=label):
                with _KeepAliveMockServer(_handler) as srv:
                    with run_bench.HttpSession() as sess:
                        first_stream = run_bench.stream_chat(
                            srv.url + "/chat/completions",
                            {"model": "m", "messages": [{"role": "user", "content": "hi"}]},
                            "",
                            retries=0,
                            session=sess,
                        )
                        self.assertGreaterEqual(first_stream["connect_s"], 0.0)
                        self.assertIsNotNone(sess.sock)
                        nodelay = sess.sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)
                        self.assertNotEqual(nodelay, 0)

                        # Remaining stream requests reuse the same socket
                        for _ in range(n_stream - 1):
                            res = run_bench.stream_chat(
                                srv.url + "/chat/completions",
                                {"model": "m", "messages": [{"role": "user", "content": "hi"}]},
                                "",
                                retries=0,
                                session=sess,
                            )
                            self.assertEqual(res["connect_s"], 0.0)
                            row = run_bench.timings(res)
                            self.assertIn("connect_s", row)
                            self.assertEqual(row["connect_s"], 0.0)

                        # JSON requests also reuse the same socket
                        for _ in range(n_json):
                            jres = run_bench.http_json(
                                srv.url + "/chat/completions",
                                {"model": "m", "messages": [{"role": "user", "content": "hi"}]},
                                "",
                                retries=0,
                                session=sess,
                            )
                            self.assertEqual(jres["choices"][0]["message"]["content"], "ok")

                    self.assertEqual(len(srv.requests), n_stream + n_json)
                    self.assertEqual(srv.tcp_connections, 1)
                    self.assertTrue(
                        all((h or "").lower() == "keep-alive" for h in srv.connection_headers)
                    )

    def test_stale_keep_alive_socket_recovers_once_for_http_json_and_stream_chat(self):
        # Server responds with Connection: keep-alive on request 1, then immediately
        # closes the server-side socket so the client's cached socket is stale for request 2.
        def _handler(req_num, path, body, handler):
            if body.get("stream"):
                payload = _sse_response(["hello", " world"], 16, 4)
                ctype = "text/event-stream"
            else:
                payload = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
                ctype = "application/json"
            handler.send_response(200)
            handler.send_header("Content-Type", ctype)
            handler.send_header("Content-Length", str(len(payload)))
            handler.send_header("Connection", "keep-alive")
            handler.end_headers()
            handler.wfile.write(payload)
            handler.wfile.flush()
            if req_num == 1:
                # Close idle socket server-side without telling client via Connection: close
                handler.close_connection = True
            return None

        # Test http_json stale socket recovery with retries=0
        with _KeepAliveMockServer(_handler) as srv:
            with run_bench.HttpSession() as sess:
                r1 = run_bench.http_json(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(r1["choices"][0]["message"]["content"], "ok")
                r2 = run_bench.http_json(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(r2["choices"][0]["message"]["content"], "ok")
            self.assertEqual(srv.tcp_connections, 2)

        # Test stream_chat stale socket recovery with retries=0
        with _KeepAliveMockServer(_handler) as srv:
            with run_bench.HttpSession() as sess:
                s1 = run_bench.stream_chat(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(s1["text"], "hello world")
                s2 = run_bench.stream_chat(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(s2["text"], "hello world")
            self.assertEqual(srv.tcp_connections, 2)

    def test_server_connection_close_header_closes_and_reconnects_cleanly(self):
        def _handler(req_num, path, body, handler):
            extra = {"Connection": "close"} if req_num == 1 else {}
            return 200, "application/json", json.dumps(
                {"choices": [{"message": {"content": f"resp-{req_num}"}}]}
            ).encode("utf-8"), extra

        with _KeepAliveMockServer(_handler) as srv:
            with run_bench.HttpSession() as sess:
                r1 = run_bench.http_json(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(r1["choices"][0]["message"]["content"], "resp-1")
                self.assertIsNone(sess.sock)
                r2 = run_bench.http_json(
                    srv.url + "/chat/completions", {"model": "m"}, "", retries=0, session=sess
                )
                self.assertEqual(r2["choices"][0]["message"]["content"], "resp-2")
                self.assertIsNotNone(sess.sock)
            self.assertEqual(srv.tcp_connections, 2)

    def test_http_500_raises_immediately_without_retrying(self):
        def _handler(req_num, path, body, handler):
            return 500, "application/json", b'{"error":"internal"}', {}

        with _KeepAliveMockServer(_handler) as srv:
            with mock.patch("time.sleep") as mock_sleep:
                with run_bench.HttpSession() as sess:
                    with self.assertRaises(urllib.error.HTTPError) as ctx1:
                        run_bench.http_json(
                            srv.url + "/chat/completions", {"model": "m"}, "", session=sess
                        )
                    self.assertEqual(ctx1.exception.code, 500)
                    with self.assertRaises(urllib.error.HTTPError) as ctx2:
                        run_bench.stream_chat(
                            srv.url + "/chat/completions", {"model": "m"}, "", session=sess
                        )
                    self.assertEqual(ctx2.exception.code, 500)
            self.assertEqual(len(srv.requests), 2)
            mock_sleep.assert_not_called()

    def test_mid_stream_disconnect_raises_immediately_without_retrying(self):
        def _handler(req_num, path, body, handler):
            partial = b'data: {"choices":[{"delta":{"content":"hi"},"finish_reason":null}]}\n\n'
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Content-Length", str(len(partial) + 500))
            handler.send_header("Connection", "keep-alive")
            handler.end_headers()
            handler.wfile.write(partial)
            handler.wfile.flush()
            # Abruptly close socket mid-stream without sending remaining bytes or [DONE]
            handler.close_connection = True
            return None

        with _KeepAliveMockServer(_handler) as srv:
            with mock.patch("time.sleep") as mock_sleep:
                with run_bench.HttpSession() as sess:
                    with self.assertRaises(run_bench.MidStreamError):
                        run_bench.stream_chat(
                            srv.url + "/chat/completions",
                            {"model": "m"},
                            "",
                            retries=2,
                            retry_backoff=0.01,
                            session=sess,
                        )
                    self.assertIsNone(sess.sock)
            self.assertEqual(len(srv.requests), 1)
            mock_sleep.assert_not_called()

    def test_https_url_selects_https_connection(self):
        fake_sock = mock.MagicMock()
        fake_resp = mock.MagicMock()
        fake_resp.status = 200
        fake_resp.reason = "OK"
        fake_resp.will_close = False
        fake_resp.getheader.return_value = "keep-alive"
        fake_resp.read.return_value = b'{"ok": true}'

        fake_conn = mock.MagicMock()
        fake_conn.sock = fake_sock
        fake_conn.getresponse.return_value = fake_resp

        with mock.patch("http.client.HTTPSConnection", return_value=fake_conn) as mock_https:
            with run_bench.HttpSession() as sess:
                res = run_bench.http_json(
                    "https://api.example.com/v1/chat/completions",
                    {"model": "m"},
                    "secret-key",
                    retries=0,
                    session=sess,
                )
            self.assertEqual(res, {"ok": True})
            mock_https.assert_called_once()
            args, kwargs = mock_https.call_args
            self.assertEqual(args[:2], ("api.example.com", 443))
            fake_conn.connect.assert_called_once()
            fake_sock.setsockopt.assert_called_once_with(
                socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
            )
            fake_conn.close.assert_called_once()

    def test_full_mock_tier_a_all_suites_and_compile_report(self):
        def _handler(req_num, path, body, handler):
            if body.get("stream"):
                return 200, "text/event-stream", _sse_response(
                    ["first", " second", " third"], prompt_tokens=128, completion_tokens=16
                ), {}
            if body.get("tools"):
                fn = body["tools"][0]["function"]["name"]
                resp_obj = {
                    "choices": [{
                        "message": {
                            "content": None,
                            "tool_calls": [{
                                "function": {"name": fn, "arguments": "{}"}
                            }],
                        }
                    }]
                }
            else:
                resp_obj = {"choices": [{"message": {"content": "42"}}]}
            return 200, "application/json", json.dumps(resp_obj).encode("utf-8"), {}

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "tier_a_run"
            with _KeepAliveMockServer(_handler) as srv:
                for suite, extra in (
                    ("speed", ["--tier", "A", "--n", "3"]),
                    ("sanity", []),
                    ("quality", []),
                    ("parity", ["--parity-items", "20"]),
                ):
                    before_conns = srv.tcp_connections
                    stdout_buf = io.StringIO()
                    stderr_buf = io.StringIO()
                    with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                        rc = run_bench.main([
                            "--url", srv.url,
                            "--model", "mock-model",
                            "--suite", suite,
                            "--retries", "0",
                            "--out", str(out_dir),
                            *extra,
                        ])
                    self.assertEqual(rc, 0, f"suite {suite} failed: {stderr_buf.getvalue()}")
                    self.assertEqual(
                        srv.tcp_connections - before_conns, 1,
                        f"suite {suite} should open exactly 1 TCP connection",
                    )
                self.assertEqual(len(srv.requests), 58)

            data = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            self.assertEqual(set(data["suites"].keys()), {"speed", "sanity", "quality", "parity"})
            speed_cells = data["suites"]["speed"]["cells"]
            self.assertEqual(len(speed_cells), 4)
            for cell in speed_cells.values():
                self.assertEqual(cell["n_valid"], 3)
                for row in cell["runs"]:
                    for col in ("ttft_s", "e2e_s", "post_first_rate", "tpot_s", "cold_input_rate", "connect_s"):
                        self.assertIn(col, row)

            text, row, compact = compile_report.render(out_dir)
            self.assertIn("p0_code_g1024", text)
            self.assertIn("p131071_summarize_g512", text)
            self.assertEqual(row["模型名称"], "mock-model")
            self.assertEqual(compact["模型"], "mock-model")


if __name__ == "__main__":
    unittest.main()
