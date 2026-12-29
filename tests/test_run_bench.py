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
REPO_ROOT = ROOT
RUN_BENCH_PATH = REPO_ROOT / "harness" / "run_bench.py"
sys.path.insert(0, str(REPO_ROOT / "harness"))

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


CANARY_TOKEN = "CANARY_TEST_TOKEN_9f8e7d"


class _MockChatServer:
    """Minimal OpenAI-compatible HTTP server bound to 127.0.0.1 on an ephemeral port."""

    def __init__(self):
        self.received_auth_headers = []
        self.request_count = 0
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                parent.request_count += 1
                parent.received_auth_headers.append(self.headers.get("Authorization"))
                payload = {
                    "choices": [{"message": {"content": "42"}}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 1},
                }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


class ValidateUrlTests(unittest.TestCase):
    def test_allows_https_with_or_without_key(self):
        run_bench.validate_url("https://api.example.com/v1", key="")
        run_bench.validate_url("https://api.example.com/v1", key="secret-token")

    def test_allows_loopback_http_with_key(self):
        for url in (
            "http://127.0.0.1:8000/v1",
            "http://localhost:8000/v1",
            "http://[::1]:8000/v1",
            "HTTP://LOCALHOST:8000/v1",
        ):
            with self.subTest(url=url):
                run_bench.validate_url(url, key="secret-token")

    def test_allows_non_loopback_http_without_key(self):
        run_bench.validate_url("http://192.168.1.10:8000/v1", key="")
        run_bench.validate_url("http://example.com/v1", key="")

    def test_rejects_non_http_schemes(self):
        for url in (
            "file:///etc/passwd",
            "ftp://example.com/v1",
            "gopher://127.0.0.1:8000",
            "127.0.0.1:8000/v1",
            "",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    run_bench.validate_url(url, key="")

    def test_rejects_missing_hostname(self):
        with self.assertRaises(ValueError):
            run_bench.validate_url("http:///v1", key="")

    def test_rejects_non_loopback_http_with_key_by_default(self):
        for url in (
            "http://example.com/v1",
            "http://192.168.1.10:8000/v1",
            "http://[::2]:8000/v1",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    run_bench.validate_url(url, key="secret-token")

    def test_allows_non_loopback_http_with_key_when_opted_in(self):
        run_bench.validate_url(
            "http://example.com/v1", key="secret-token", allow_insecure_http=True
        )


class DirectHttpGuardTests(unittest.TestCase):
    def test_http_json_blocks_non_loopback_http_before_urlopen(self):
        with mock.patch.object(run_bench._OPENER, "open") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.http_json(
                    "http://example.com/v1/chat/completions",
                    {"model": "m"},
                    key="secret-token",
                )
            mock_open.assert_not_called()

    def test_stream_chat_blocks_non_loopback_http_before_urlopen(self):
        with mock.patch.object(run_bench._OPENER, "open") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.stream_chat(
                    "http://example.com/v1/chat/completions",
                    {"model": "m"},
                    key="secret-token",
                )
            mock_open.assert_not_called()

    def test_http_json_blocks_file_scheme_before_urlopen(self):
        with mock.patch.object(run_bench._OPENER, "open") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.http_json("file:///etc/passwd", {}, key="")
            mock_open.assert_not_called()

    def test_http_json_allows_non_loopback_http_with_opt_in(self):
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(b'{"ok": true}')
        with mock.patch.object(
            run_bench._OPENER, "open", return_value=fake_resp
        ) as mock_open:
            res = run_bench.http_json(
                "http://example.com/v1/chat/completions",
                {"model": "m"},
                key="secret-token",
                allow_insecure_http=True,
            )
            self.assertEqual(res, {"ok": True})
            mock_open.assert_called_once()
            req = mock_open.call_args[0][0]
            self.assertEqual(req.get_header("Authorization"), "Bearer secret-token")


class CliCredentialAndHttpTests(unittest.TestCase):
    def _run_cli(self, args, env_overrides=None):
        env = os.environ.copy()
        env.pop("BENCH_API_KEY", None)
        env.pop("BENCH_URL", None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [sys.executable, str(RUN_BENCH_PATH), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_cli_rejects_api_key_flag_and_sends_no_request(self):
        with _MockChatServer() as srv, tempfile.TemporaryDirectory() as tmp:
            proc = self._run_cli(
                [
                    "--url",
                    f"http://127.0.0.1:{srv.port}/v1",
                    "--model",
                    "test-model",
                    "--api-key",
                    "CANARY_API_KEY_MARKER_12345",
                    "--suite",
                    "quality",
                    "--out",
                    str(Path(tmp) / "out"),
                ]
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("unrecognized arguments: --api-key", proc.stderr)
            self.assertEqual(srv.request_count, 0)
            self.assertEqual(srv.received_auth_headers, [])

    def test_bench_api_key_env_works_on_loopback(self):
        with _MockChatServer() as srv, tempfile.TemporaryDirectory() as tmp:
            proc = self._run_cli(
                [
                    "--url",
                    f"http://127.0.0.1:{srv.port}/v1",
                    "--model",
                    "test-model",
                    "--suite",
                    "quality",
                    "--out",
                    str(Path(tmp) / "out"),
                ],
                env_overrides={"BENCH_API_KEY": "env-secret-token"},
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertGreater(srv.request_count, 0)
            self.assertTrue(
                all(h == "Bearer env-secret-token" for h in srv.received_auth_headers)
            )

    def test_api_key_file_strips_newline_and_works_on_loopback(self):
        with _MockChatServer() as srv, tempfile.TemporaryDirectory() as tmp:
            key_file = Path(tmp) / "api.key"
            key_file.write_text("file-secret-token\n", encoding="utf-8")
            proc = self._run_cli(
                [
                    "--url",
                    f"http://127.0.0.1:{srv.port}/v1",
                    "--model",
                    "test-model",
                    "--api-key-file",
                    str(key_file),
                    "--suite",
                    "quality",
                    "--out",
                    str(Path(tmp) / "out"),
                ],
                env_overrides={"BENCH_API_KEY": "env-should-not-win"},
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertGreater(srv.request_count, 0)
            self.assertTrue(
                all(h == "Bearer file-secret-token" for h in srv.received_auth_headers)
            )

    def test_missing_api_key_file_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_cli(
                [
                    "--url",
                    "http://127.0.0.1:8000/v1",
                    "--model",
                    "test-model",
                    "--api-key-file",
                    str(Path(tmp) / "does-not-exist.key"),
                    "--suite",
                    "quality",
                    "--out",
                    str(Path(tmp) / "out"),
                ]
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("failed to read --api-key-file", proc.stderr)

    def test_non_loopback_http_with_key_fails_unless_opted_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = self._run_cli(
                [
                    "--url",
                    "http://example.invalid:8000/v1",
                    "--model",
                    "test-model",
                    "--suite",
                    "quality",
                    "--out",
                    str(Path(tmp) / "out"),
                ],
                env_overrides={"BENCH_API_KEY": "secret-token"},
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("--allow-insecure-http", proc.stderr)

    def test_non_loopback_http_with_key_succeeds_with_allow_insecure_http(self):
        def fake_urlopen(req, timeout=1800):
            self.assertEqual(req.get_header("Authorization"), "Bearer secret-token")
            payload = json.dumps(
                {"choices": [{"message": {"content": "42"}}]}
            ).encode("utf-8")
            cm = mock.MagicMock()
            cm.__enter__.return_value = io.BytesIO(payload)
            return cm

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            argv = [
                "run_bench.py",
                "--url",
                "http://example.invalid:8000/v1",
                "--model",
                "test-model",
                "--suite",
                "quality",
                "--allow-insecure-http",
                "--out",
                str(out_dir),
            ]
            with mock.patch.object(sys, "argv", argv), mock.patch.dict(
                os.environ, {"BENCH_API_KEY": "secret-token"}, clear=False
            ), mock.patch.object(
                run_bench._OPENER, "open", side_effect=fake_urlopen
            ) as mock_open:
                run_bench.main()
                self.assertEqual(mock_open.call_count, len(run_bench.QUALITY_ITEMS))
                self.assertTrue((out_dir / "results.json").exists())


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


if __name__ == "__main__":
    unittest.main()
