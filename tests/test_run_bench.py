import http.server
import io
import json
import os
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

import run_bench  # noqa: E402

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
