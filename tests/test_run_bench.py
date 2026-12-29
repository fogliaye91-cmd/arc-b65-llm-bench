import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_BENCH_PATH = REPO_ROOT / "harness" / "run_bench.py"
sys.path.insert(0, str(REPO_ROOT / "harness"))

import run_bench  # noqa: E402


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
        with mock.patch("urllib.request.urlopen") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.http_json(
                    "http://example.com/v1/chat/completions",
                    {"model": "m"},
                    key="secret-token",
                )
            mock_open.assert_not_called()

    def test_stream_chat_blocks_non_loopback_http_before_urlopen(self):
        with mock.patch("urllib.request.urlopen") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.stream_chat(
                    "http://example.com/v1/chat/completions",
                    {"model": "m"},
                    key="secret-token",
                )
            mock_open.assert_not_called()

    def test_http_json_blocks_file_scheme_before_urlopen(self):
        with mock.patch("urllib.request.urlopen") as mock_open:
            with self.assertRaises(ValueError):
                run_bench.http_json("file:///etc/passwd", {}, key="")
            mock_open.assert_not_called()

    def test_http_json_allows_non_loopback_http_with_opt_in(self):
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = io.BytesIO(b'{"ok": true}')
        with mock.patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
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
            ), mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as mock_open:
                run_bench.main()
                self.assertEqual(mock_open.call_count, len(run_bench.QUALITY_ITEMS))
                self.assertTrue((out_dir / "results.json").exists())


if __name__ == "__main__":
    unittest.main()
