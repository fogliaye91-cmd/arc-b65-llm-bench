#!/usr/bin/env python3
"""Unit and integration tests for harness/run_bench.py."""

import contextlib
import http.server
import io
import json
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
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


if __name__ == "__main__":
    unittest.main()
