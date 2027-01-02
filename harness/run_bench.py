#!/usr/bin/env python3
"""arc-b65-llm-bench harness - TESTING-STANDARD v1.0 implementation.

Suites
  speed   : Tier A (4 cells) / Tier B-C (18 cells). 1 warmup discarded + n measured,
            median reported. Each measured request carries a unique entropy prefix so
            the prefix cache stays cold.
  sanity  : 12 frozen checks (fixtures/sanity-12.json). Denominator is always 12.
  quality : 10-item exact-answer battery, strict + semantic reported separately.
  parity  : fixtures/parity-prompts.json (first 20 fixed items + optional parametric
            extension is NOT shipped here; keep N identical across both arms).

Timing columns (client monotonic clock, kept separate, never merged):
  ttft_s           request send -> first SSE output token
  cold_input_rate  prompt_tokens / ttft_s        (includes scheduling, not engine-native)
  post_first_rate  (completion_tokens - 1) / (end - first_token)   == tokSOut (headline)
  tpot_s           (end - first_token) / (completion_tokens - 1)
  e2e_s            request send -> completion

Examples
  python3 harness/run_bench.py --model my-model --suite speed --tier A --n 3 --out runs/x
  python3 harness/run_bench.py --model my-model --suite sanity --out runs/x
  python3 harness/run_bench.py --model my-model --suite parity --parity-items 20 \
      --parity-label drafter-on --out runs/x

Endpoint comes from --url or env BENCH_URL; key comes from --api-key-file or env BENCH_API_KEY.
Results are merged into <out>/results.json (canonical source of truth).
"""
import argparse
import hashlib
import http.client
import io
import json
import os
import socket
import ssl
import statistics
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
DEFAULT_CORPUS = FIXTURES / "corpus"

RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
STALE_SOCKET_ERRORS = (
    http.client.RemoteDisconnected,
    http.client.BadStatusLine,
    BrokenPipeError,
    ConnectionResetError,
)
TRANSPORT_ERRORS = (
    urllib.error.URLError,
    TimeoutError,
    OSError,
    http.client.HTTPException,
)


class MidStreamError(RuntimeError):
    """Raised when a streaming response fails mid-stream; never silently retried."""


REQUEST_ERRORS = (
    urllib.error.HTTPError,
    urllib.error.URLError,
    TimeoutError,
    OSError,
    http.client.HTTPException,
    json.JSONDecodeError,
    KeyError,
    IndexError,
    TypeError,
    RuntimeError,
)


class BenchInputError(ValueError):
    """Raised when CLI inputs, corpus, fixtures, or existing results.json are invalid."""


# ---------------------------------------------------------------- io helpers

def load_results(path):
    """Load existing results.json if present; raise BenchInputError on corrupt/unreadable file."""
    path = Path(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        raise BenchInputError(f"failed to load existing results file {path}: {e}") from e
    if not isinstance(data, dict):
        raise BenchInputError(
            f"existing results file {path} must contain a JSON object, got {type(data).__name__}"
        )
    if "suites" in data and not isinstance(data["suites"], dict):
        raise BenchInputError(
            f"existing results file {path} has non-object 'suites' field"
        )
    return data


def load_fixture(path):
    """Load a JSON fixture with an 'items' list; raise BenchInputError if missing or malformed."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise BenchInputError(f"failed to load fixture {path}: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BenchInputError(
            f"malformed fixture {path}: expected JSON object with 'items' list"
        )
    return data


def write_json_atomic(path, data):
    """Write JSON atomically via a temporary file in the same directory and os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_checkpoint(path, out, suite_name, cur):
    """Attach suite state and write results.json atomically."""
    out["suites"][suite_name] = cur
    write_json_atomic(path, out)


# ---------------------------------------------------------------- http

_ALLOWED_SCHEMES = ("http", "https")
_SENSITIVE_HEADERS = frozenset({"authorization", "proxy-authorization"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

def validate_url(url, key="", allow_insecure_http=False):
    """Validate endpoint URL scheme/host/port and guard cleartext HTTP with credentials."""
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ValueError(
            f"unsupported URL scheme {parsed.scheme!r}; only http and https are allowed"
        )
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"URL is missing a hostname: {url!r}")
    _ = parsed.port  # raises ValueError on invalid port numbers
    if key and scheme == "http" and host not in LOOPBACK_HOSTS and not allow_insecure_http:
        raise ValueError(
            f"Refusing to send API key over cleartext http:// to non-loopback host {host!r}; "
            "use https:// or pass --allow-insecure-http to override"
        )
    return parsed

def _url_origin(url):
    parsed = validate_url(url)
    scheme = parsed.scheme.lower()
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    return (scheme, parsed.hostname.lower(), port)

class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject non-HTTP(S) redirects and strip credentials across origin boundaries."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_url = (
            newurl if urllib.parse.urlparse(newurl).scheme
            else urllib.parse.urljoin(req.full_url, newurl)
        )
        try:
            new_origin = _url_origin(resolved_url)
        except ValueError as exc:
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"{msg} - Redirection to url '{newurl}' is not allowed: {exc}",
                headers,
                fp,
            ) from exc

        new_req = super().redirect_request(req, fp, code, msg, headers, resolved_url)
        if new_req is None:
            return None

        if _url_origin(req.full_url) != new_origin:
            for hdr_dict in (new_req.headers, new_req.unredirected_hdrs):
                for hdr in [k for k in hdr_dict if k.lower() in _SENSITIVE_HEADERS]:
                    del hdr_dict[hdr]
        return new_req

_OPENER = urllib.request.build_opener(SafeRedirectHandler())
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 10


def _headers(key):
    h = {
        "Content-Type": "application/json",
        "Connection": "keep-alive",
    }
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


class HttpSession:
    """Reusable stdlib HTTP/1.1 keep-alive session with TCP_NODELAY."""

    def __init__(self, timeout=1800, ssl_context=None):
        self.timeout = timeout
        self._ssl_context = ssl_context
        self._conn = None
        self._origin = None

    @property
    def sock(self):
        return self._conn.sock if self._conn is not None else None

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
            self._origin = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _connect(self, scheme, host, port, timeout):
        """Ensure an active connection to (scheme, host, port); return (conn, connect_s, reused)."""
        origin = (scheme, host, port)
        if self._conn is not None and self._origin == origin and self._conn.sock is not None:
            self._conn.timeout = timeout
            try:
                self._conn.sock.settimeout(timeout)
            except OSError:
                pass
            return self._conn, 0.0, True

        self.close()
        if scheme == "https":
            ctx = self._ssl_context if self._ssl_context is not None else ssl.create_default_context()
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)

        t_conn0 = time.monotonic()
        try:
            conn.connect()
            if conn.sock is not None:
                conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise
        connect_s = time.monotonic() - t_conn0
        self._conn = conn
        self._origin = origin
        return conn, connect_s, False

    def finish_response(self, resp):
        """Close the underlying connection if the server requested close."""
        conn_hdr = (resp.getheader("Connection") or "").lower()
        if resp.will_close or "close" in conn_hdr:
            self.close()

    def _send_and_getresponse(self, method, scheme, host, port, target, body_bytes, headers, timeout):
        """Send one request and return (resp, connect_s, t0); reconnect once on stale keep-alive socket."""
        conn, connect_s, reused = self._connect(scheme, host, port, timeout)
        t0 = time.monotonic()
        try:
            conn.request(method, target, body=body_bytes, headers=headers)
            resp = conn.getresponse()
            return resp, connect_s, t0
        except STALE_SOCKET_ERRORS:
            self.close()
            if not reused:
                raise
            # Stale idle keep-alive socket closed by server before response headers arrived:
            # reconnect once on a fresh socket and re-measure connect_s and t0.
            conn, connect_s, _ = self._connect(scheme, host, port, timeout)
            t0 = time.monotonic()
            try:
                conn.request(method, target, body=body_bytes, headers=headers)
                resp = conn.getresponse()
                return resp, connect_s, t0
            except Exception:
                self.close()
                raise
        except Exception:
            self.close()
            raise

    def open_request(self, method, url, body_bytes, headers, timeout=None):
        """Send an HTTP(S) request, following safe redirects, and return (resp, connect_s, t0).

        Raises urllib.error.HTTPError immediately on 4xx/5xx responses without retrying.
        """
        eff_timeout = self.timeout if timeout is None else timeout
        cur_method = method
        cur_url = url
        cur_body = body_bytes
        cur_headers = dict(headers)

        for _ in range(_MAX_REDIRECTS + 1):
            parts = urllib.parse.urlsplit(cur_url)
            scheme = parts.scheme.lower()
            host = parts.hostname
            port = parts.port if parts.port is not None else (443 if scheme == "https" else 80)
            target = parts.path or "/"
            if parts.query:
                target = f"{target}?{parts.query}"

            resp, connect_s, t0 = self._send_and_getresponse(
                cur_method, scheme, host, port, target, cur_body, cur_headers, eff_timeout
            )

            if resp.status in _REDIRECT_CODES:
                location = resp.getheader("Location")
                if location is not None:
                    try:
                        resp.read()
                    except Exception:
                        self.close()
                    else:
                        self.finish_response(resp)

                    resolved_url = (
                        location if urllib.parse.urlsplit(location).scheme
                        else urllib.parse.urljoin(cur_url, location)
                    )
                    try:
                        new_origin = _url_origin(resolved_url)
                    except ValueError as exc:
                        raise urllib.error.HTTPError(
                            cur_url,
                            resp.status,
                            f"{resp.reason} - Redirection to url '{location}' is not allowed: {exc}",
                            resp.headers,
                            None,
                        ) from exc

                    if _url_origin(cur_url) != new_origin:
                        for hdr in [k for k in cur_headers if k.lower() in _SENSITIVE_HEADERS]:
                            del cur_headers[hdr]

                    if resp.status in (301, 302, 303):
                        cur_method = "GET"
                        cur_body = None
                        for hdr in [k for k in cur_headers if k.lower() in ("content-type", "content-length")]:
                            del cur_headers[hdr]

                    cur_url = resolved_url
                    continue

            if resp.status >= 400:
                try:
                    err_body = resp.read()
                except Exception:
                    err_body = b""
                    self.close()
                else:
                    self.finish_response(resp)
                raise urllib.error.HTTPError(
                    cur_url, resp.status, resp.reason, resp.headers, io.BytesIO(err_body)
                )

            return resp, connect_s, t0

        raise urllib.error.HTTPError(
            cur_url, 310, f"Too many redirects (>{_MAX_REDIRECTS})", {}, None
        )


def _run_with_retries(fn, retries=2, retry_backoff=1.0):
    """Execute fn() with bounded exponential backoff on transient transport / HTTP errors."""
    attempts = max(0, int(retries)) + 1
    backoff = max(0.0, float(retry_backoff))
    for attempt in range(attempts):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            if e.code not in RETRYABLE_STATUS_CODES or attempt >= attempts - 1:
                raise
            err = e
            try:
                e.close()
            except Exception:
                pass
        except TRANSPORT_ERRORS as e:
            if attempt >= attempts - 1:
                raise
            err = e
        delay = backoff * (2 ** attempt)
        print(
            f"  [retry {attempt + 1}/{attempts - 1}] {type(err).__name__}: {err}"
            f" (backoff {delay:.2f}s)",
            file=sys.stderr,
            flush=True,
        )
        if delay > 0:
            time.sleep(delay)


def http_json(url, body, key, timeout=1800, retries=2, retry_backoff=1.0,
              allow_insecure_http=False, session=None):
    validate_url(url, key=key, allow_insecure_http=allow_insecure_http)
    payload = json.dumps(body).encode("utf-8")
    headers = _headers(key)
    own_session = session is None
    sess = HttpSession(timeout=timeout) if own_session else session

    def _once():
        resp, _, _ = sess.open_request("POST", url, payload, headers, timeout=timeout)
        try:
            raw = resp.read()
        except Exception:
            sess.close()
            raise
        sess.finish_response(resp)
        return json.loads(raw.decode("utf-8"))

    try:
        return _run_with_retries(_once, retries=retries, retry_backoff=retry_backoff)
    finally:
        if own_session:
            sess.close()


def stream_chat(url, body, key, timeout=1800, retries=2, retry_backoff=1.0,
                allow_insecure_http=False, session=None):
    """Streaming chat; returns timings + usage. First token = first non-empty delta."""
    validate_url(url, key=key, allow_insecure_http=allow_insecure_http)
    body = dict(body)
    body["stream"] = True
    body.setdefault("stream_options", {"include_usage": True})
    payload = json.dumps(body).encode("utf-8")
    headers = _headers(key)
    own_session = session is None
    sess = HttpSession(timeout=timeout) if own_session else session

    def _once():
        resp, connect_s, t0 = sess.open_request("POST", url, payload, headers, timeout=timeout)
        first_t = None
        usage = None
        finish = None
        parts = []
        saw_done = False
        try:
            while True:
                raw = resp.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    saw_done = True
                    break
                try:
                    obj = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("usage"):
                    usage = obj["usage"]
                ch = (obj.get("choices") or [{}])[0]
                if not isinstance(ch, dict):
                    continue
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
                delta = ch.get("delta") or {}
                if not isinstance(delta, dict):
                    continue
                piece = (delta.get("content") or delta.get("reasoning")
                         or delta.get("reasoning_content") or "")
                if piece and first_t is None:
                    first_t = time.monotonic()
                if piece:
                    parts.append(piece)
            t1 = time.monotonic()
            if not saw_done and resp.length is not None and resp.length > 0:
                sess.close()
                raise MidStreamError(
                    f"mid-stream disconnect: truncated response ({resp.length} unread bytes)"
                )
            # Fully drain any trailing SSE bytes (e.g., blank line / chunked trailer)
            # so the keep-alive socket remains reusable.
            resp.read()
        except MidStreamError:
            sess.close()
            raise
        except TRANSPORT_ERRORS as e:
            sess.close()
            raise MidStreamError(f"mid-stream disconnect: {type(e).__name__}: {e}") from e
        except Exception:
            sess.close()
            raise
        else:
            sess.finish_response(resp)

        if first_t is None:
            raise RuntimeError("no output tokens received")
        return {"ttft_s": round(first_t - t0, 4), "e2e_s": round(t1 - t0, 4),
                "first_to_end_s": round(t1 - first_t, 4),
                "connect_s": round(connect_s, 6),
                "text": "".join(parts),
                "usage": usage, "finish_reason": finish}

    try:
        return _run_with_retries(_once, retries=retries, retry_backoff=retry_backoff)
    finally:
        if own_session:
            sess.close()

def timings(r):
    u = r["usage"] or {}
    pt = int(u.get("prompt_tokens", 0))
    ct = int(u.get("completion_tokens", 0))
    row = {"ttft_s": r["ttft_s"], "e2e_s": r["e2e_s"], "prompt_tokens": pt,
           "completion_tokens": ct, "finish_reason": r["finish_reason"]}
    if "connect_s" in r:
        row["connect_s"] = r["connect_s"]
    if ct >= 2:
        post = (ct - 1) / r["first_to_end_s"] if r["first_to_end_s"] > 0 else None
        row["post_first_rate"] = round(post, 2) if post else None
        row["tpot_s"] = round(r["first_to_end_s"] / (ct - 1), 5) if post else None
    if pt and r["ttft_s"] > 0:
        row["cold_input_rate"] = round(pt / r["ttft_s"], 2)
    row["sha256"] = hashlib.sha256(r["text"].encode()).hexdigest()[:16]
    return row

# ---------------------------------------------------------------- corpus / cells

class CorpusReader:
    """Validate and incrementally cache sorted .md corpus reads on demand."""

    def __init__(self, corpus_dir):
        p = Path(corpus_dir)
        if not p.exists():
            raise BenchInputError(f"corpus directory does not exist: {p}")
        if not p.is_dir():
            raise BenchInputError(f"corpus path is not a directory: {p}")
        md_files = sorted(p.rglob("*.md"))
        if not md_files:
            raise BenchInputError(f"corpus directory contains no .md files: {p}")
        self.corpus_dir = corpus_dir
        self._md_files = md_files
        self._next_idx = 0
        self._chunks = []
        self._total_chars = 0
        self._text_cache = {}
        has_text = False
        while self._next_idx < len(self._md_files):
            if self._read_next().strip():
                has_text = True
                break
        if not has_text:
            raise BenchInputError(f"corpus directory has no non-empty .md files: {p}")

    @property
    def md_files(self):
        return list(self._md_files)

    def _read_next(self):
        f = self._md_files[self._next_idx]
        self._next_idx += 1
        try:
            t = f.read_text(errors="replace")
        except OSError as e:
            raise BenchInputError(f"failed to read corpus file {f}: {e}") from e
        if t:
            self._chunks.append(t)
            self._total_chars += len(t)
        return t

    def build_text(self, target_tokens):
        """Assemble frozen corpus text until ~target_tokens (4 chars/token heuristic;
        actual prompt_tokens come from the server usage, never from this estimate)."""
        cached = self._text_cache.get(target_tokens)
        if cached is not None:
            return cached
        need = target_tokens * 4
        while self._total_chars < need and self._next_idx < len(self._md_files):
            self._read_next()
        buf, total = [], 0
        for t in self._chunks:
            buf.append(t)
            total += len(t)
            if total >= need:
                break
        text = "\n\n".join(buf)[:need]
        if not text.strip():
            raise BenchInputError(
                f"corpus directory produced empty prompt text: {self.corpus_dir}"
            )
        self._text_cache[target_tokens] = text
        return text


def validate_corpus_dir(corpus_dir):
    """Verify corpus_dir exists, is a directory, and has at least one non-empty .md file."""
    return CorpusReader(corpus_dir).md_files


def build_text(target_tokens, corpus_dir):
    """Assemble frozen corpus text until ~target_tokens (4 chars/token heuristic;
    actual prompt_tokens come from the server usage, never from this estimate)."""
    return CorpusReader(corpus_dir).build_text(target_tokens)

CODE_P = ("Write a complete Python implementation of an LRU cache with threading locks "
          "and benchmarks.")
REASON_P = ("A train travels 120 km at 60 km/h and returns 120 km at 40 km/h. Explain the "
            "average speed for the whole journey, showing the calculation.")
SUM_TAIL = "\n\nSummarize the above technical notes accurately in about 300 words."
CONT_TAIL = "\n\nContinue with an in-depth technical discussion of cache eviction strategies."

_CELL_SPECS = {
    # Tier A quick set (4 cells)
    "p0_code_g1024": (CODE_P, 1024, None),
    "p0_reasoning_g1024": (REASON_P, 1024, None),
    "p8192_summarize_g512": ((8192, SUM_TAIL), 512, None),
    "p27000_summarize_g512": ((27000, SUM_TAIL), 512, None),
    "p131071_summarize_g512": ((131071, SUM_TAIL), 512, None),
    # Tier B/C cold-input matrix (g1): prefill cells
    "p512_g1": ((512, CONT_TAIL), 1, None),
    "p2048_g1": ((2048, CONT_TAIL), 1, None),
    "p4096_g1": ((4096, CONT_TAIL), 1, None),
    "p8192_g1": ((8192, CONT_TAIL), 1, None),
    "p131071_g1": ((131071, CONT_TAIL), 1, None),
    # Tier B/C decode matrix (locked output length, short runs excluded)
    "p512_g32": ((512, CONT_TAIL), 32, 32),
    "p512_g128": ((512, CONT_TAIL), 128, 128),
    "p512_g256": ((512, CONT_TAIL), 256, 256),
    "p512_g512": ((512, CONT_TAIL), 512, 512),
    "p8192_g32": ((8192, CONT_TAIL), 32, 32),
    "p8192_g128": ((8192, CONT_TAIL), 128, 128),
    "p8192_g256": ((8192, CONT_TAIL), 256, 256),
    "p8192_g512": ((8192, CONT_TAIL), 512, 512),
    "p131071_g128": ((131071, CONT_TAIL), 128, 128),
}

_TIERS = {
    "A": ["p0_code_g1024", "p0_reasoning_g1024",
          "p27000_summarize_g512", "p131071_summarize_g512"],
    "B": ["p0_code_g1024", "p0_reasoning_g1024", "p8192_summarize_g512",
          "p131071_summarize_g512",
          "p512_g1", "p2048_g1", "p4096_g1", "p8192_g1", "p131071_g1",
          "p512_g32", "p512_g128", "p512_g256", "p512_g512",
          "p8192_g32", "p8192_g128", "p8192_g256", "p8192_g512",
          "p131071_g128"],
}


def tier_cells(tier, corpus_dir, cells_filter=None, corpus_reader=None):
    """Return {name: (prompt, max_tokens, expect_exact_or_None)}."""
    names = _TIERS.get(tier) or _TIERS["B"]
    if cells_filter is not None:
        filt = set(cells_filter)
        names = [k for k in names if k in filt]
    reader = corpus_reader
    out = {}
    for name in names:
        prompt_spec, max_tokens, expect_exact = _CELL_SPECS[name]
        if isinstance(prompt_spec, tuple):
            target_tokens, tail = prompt_spec
            if reader is None:
                reader = CorpusReader(corpus_dir)
            prompt = reader.build_text(target_tokens) + tail
        else:
            prompt = prompt_spec
        out[name] = (prompt, max_tokens, expect_exact)
    return out

# ---------------------------------------------------------------- speed

def run_cell(name, prompt, max_tokens, n, key, url, model, expect_exact=None,
             retries=2, retry_backoff=1.0, allow_insecure_http=False, session=None):
    """1 warmup + n measured. expect_exact: runs whose completion_tokens differ are
    marked short=True and excluded from the median (standard §3.1)."""
    rows = []
    warmup_error = None
    for i in range(n + 1):  # index 0 = warmup (discarded)
        entropy = f"[run-{i}-{os.urandom(4).hex()}] " if i > 0 else "[warmup] "
        body = {"model": model, "messages": [{"role": "user", "content": entropy + prompt}],
                "max_tokens": max_tokens}
        try:
            row = timings(stream_chat(url + "/chat/completions", body, key,
                                      retries=retries, retry_backoff=retry_backoff,
                                      allow_insecure_http=allow_insecure_http,
                                      session=session))
        except REQUEST_ERRORS as e:
            err = f"{type(e).__name__}: {e}"
            if i == 0:
                warmup_error = err
                print(f"  [{name}] warmup WARNING: {err}", file=sys.stderr, flush=True)
                continue
            row = {"run": i, "short": False, "error": err}
            rows.append(row)
            print(f"  [{name}] run{i} ERROR: {err}", file=sys.stderr, flush=True)
            continue
        row["run"] = i
        row["short"] = bool(expect_exact and row["completion_tokens"] != expect_exact)
        if i > 0:
            rows.append(row)
        print(f"  [{name}] run{i} pt={row['prompt_tokens']} ct={row['completion_tokens']} "
              f"ttft={row['ttft_s']} post1={row.get('post_first_rate')} e2e={row['e2e_s']}"
              f"{' SHORT' if row['short'] else ''}", flush=True)
    good = [r for r in rows if not r.get("short") and not r.get("error")]
    n_short = sum(1 for r in rows if r.get("short") and not r.get("error"))
    n_error = sum(1 for r in rows if r.get("error"))
    med = {}
    for k in ("ttft_s", "e2e_s", "post_first_rate", "cold_input_rate", "tpot_s",
              "prompt_tokens", "completion_tokens"):
        vals = [r[k] for r in good if r.get(k) is not None]
        med[k] = round(statistics.median(vals), 4) if vals else None
    cell = {"cell": name, "n": n, "n_valid": len(good), "n_short": n_short,
            "median": med, "runs": rows}
    if n_error:
        cell["n_error"] = n_error
    if warmup_error:
        cell["warmup_error"] = warmup_error
    return cell

# ---------------------------------------------------------------- scoring helpers

def _no_dup_pairs(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key: {k}")
        seen.add(k)
    return dict(pairs)

def strict_json(text):
    """Parse exactly one JSON value; reject duplicate keys and extra prose."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```")[1]
        if t.startswith("json"):
            t = t[4:]
    return json.loads(t, object_pairs_hook=_no_dup_pairs)

def eq_type(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(eq_type(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(eq_type(x, y) for x, y in zip(a, b))
    return a == b

def parse_tool_call(resp):
    """Return (name, args_dict) of exactly one structured tool call, or raise."""
    msg = resp["choices"][0]["message"]
    calls = msg.get("tool_calls") or []
    if len(calls) != 1:
        raise ValueError(f"expected 1 tool call, got {len(calls)}")
    fn = calls[0]["function"]
    return fn["name"], json.loads(fn["arguments"], object_pairs_hook=_no_dup_pairs)

# ---------------------------------------------------------------- suites

def suite_sanity(args, key, out, session=None):
    fixture = load_fixture(FIXTURES / "sanity-12.json")
    retries = getattr(args, "retries", 2)
    retry_backoff = getattr(args, "retry_backoff", 1.0)
    res = []
    had_request_error = False
    try:
        for c in fixture["items"]:
            body = {"model": args.model, "temperature": 0, "max_tokens": 2048,
                    "messages": [{"role": "user", "content": c["content"]}]}
            if c["kind"] == "tool":
                body["tools"] = c["tools"]
                body["tool_choice"] = "auto"
            detail = ""
            try:
                r = http_json(args.url + "/chat/completions", body, key,
                              retries=retries, retry_backoff=retry_backoff,
                              allow_insecure_http=getattr(args, "allow_insecure_http", False),
                              session=session)
                msg = r["choices"][0]["message"]
            except REQUEST_ERRORS as e:
                ok, detail = False, f"{type(e).__name__}: {e}"
                had_request_error = True
            else:
                try:
                    if c["kind"] == "json":
                        ok = eq_type(strict_json(msg["content"] or ""), c["expected"])
                    elif c["kind"] == "exact":
                        ok = (msg["content"] or "").strip() == c["expected"]
                    else:
                        name, call_args = parse_tool_call(r)
                        ok = name == c["expected"][0] and call_args == c["expected"][1]
                except Exception as e:
                    ok, detail = False, f"{type(e).__name__}: {e}"
            item = {"id": c["id"], "category": c["category"], "passed": ok}
            if detail:
                item["reason"] = detail
            res.append(item)
            print(f"  [{'PASS' if ok else 'FAIL'}] {c['id']} ({c['category']}) {detail[:60]}",
                  flush=True)
    finally:
        cats = {}
        for cat in ("instruction", "retrieval", "tool_call"):
            sub = [r for r in res if r["category"] == cat]
            cats[cat] = {"passed": sum(r["passed"] for r in sub), "total": len(sub)}
        out["cells"]["sanity"] = {"items": res, "passed": sum(r["passed"] for r in res),
                                  "total": len(res), "categories": cats,
                                  "note": "denominator is 12; skipped/failed count in denominator"}
    return had_request_error

QUALITY_ITEMS = [
    ("arithmetic", "Return only the integer result of 137 * 29.", "3973"),
    ("average-speed", "Travel 120 km at 60 km/h then 120 km at 40 km/h. Return only the average speed in km/h, as a number.", "48"),
    ("logic", "All dax are wugs. No wugs are zibs. Can a dax be a zib? Reply only yes or no.", "no"),
    ("json", "Return exactly this JSON object with no prose: key answer has integer value 42.", '{"answer":42}'),
    ("python", "What does Python print for list(range(7))[1::2]? Return only the printed list.", "[1, 3, 5]"),
    ("capital", "What is the capital of Australia? Reply with only the city name.", "canberra"),
    ("sort", "Sort these numbers descending and reply with only the comma-separated result: 5, 41, 7, 23, 9.", "41, 23, 9, 7, 5"),
    ("math2", "If a shirt costs 80 yuan and is discounted by 25 percent, what is the final price in yuan? Reply only the number.", "60"),
    ("count", "How many letters are in the word 'strawberry'? Reply only the number.", "10"),
    ("negation", "The following sentence is false: 'The sky is not blue.' Is the sky blue? Reply only yes or no.", "yes"),
]

def suite_quality(args, key, out, session=None):
    retries = getattr(args, "retries", 2)
    retry_backoff = getattr(args, "retry_backoff", 1.0)
    res = []
    had_error = False
    try:
        for name, q, expected in QUALITY_ITEMS:
            body = {"model": args.model, "messages": [{"role": "user", "content": q}],
                    "temperature": 0, "max_tokens": 512}
            try:
                r = http_json(args.url + "/chat/completions", body, key,
                              retries=retries, retry_backoff=retry_backoff,
                              allow_insecure_http=getattr(args, "allow_insecure_http", False),
                              session=session)
                text = r["choices"][0]["message"]["content"] or ""
            except REQUEST_ERRORS as e:
                err = f"{type(e).__name__}: {e}"
                had_error = True
                res.append({"item": name, "expected": expected, "passed_strict": False,
                            "passed_semantic": False, "answer": "", "error": err})
                print(f"  [ERROR] {name}: {err[:120]}", flush=True)
                continue
            ok_str = expected.lower() in text.lower()
            ok_sem = ok_str
            try:
                ok_sem = (eq_type(strict_json(text), json.loads(expected))
                          if expected.startswith(("{", "[")) else ok_str)
            except Exception:
                pass
            res.append({"item": name, "expected": expected, "passed_strict": ok_str,
                        "passed_semantic": ok_sem, "answer": text.strip()[:200]})
            print(f"  [{'PASS' if ok_str else ('SEM' if ok_sem else 'FAIL')}] {name}: "
                  f"{text.strip()[:80]!r}", flush=True)
    finally:
        out["cells"]["battery"] = {"items": res,
                                   "pass_strict": sum(r["passed_strict"] for r in res),
                                   "pass_semantic": sum(r["passed_semantic"] for r in res),
                                   "total": len(res),
                                   "note": "both scoring levels reported per standard §5.2"}
    return had_error

def suite_parity(args, key, out, session=None):
    fixture = load_fixture(FIXTURES / "parity-prompts.json")
    retries = getattr(args, "retries", 2)
    retry_backoff = getattr(args, "retry_backoff", 1.0)
    qs = fixture["items"][:args.parity_items]
    res = []
    had_error = False
    try:
        for item in qs:
            body = {"model": args.model, "messages": [{"role": "user", "content": item["prompt"]}],
                    "temperature": 0, "max_tokens": 256}
            try:
                r = http_json(args.url + "/chat/completions", body, key,
                              retries=retries, retry_backoff=retry_backoff,
                              allow_insecure_http=getattr(args, "allow_insecure_http", False),
                              session=session)
                text = r["choices"][0]["message"]["content"] or ""
            except REQUEST_ERRORS as e:
                err = f"{type(e).__name__}: {e}"
                had_error = True
                res.append({"id": item["id"], "prompt_sha256": item["sha256"],
                            "output_sha256": None, "answer": "", "error": err})
                print(f"  [ERROR] parity {item['id']}: {err[:120]}", flush=True)
                continue
            res.append({"id": item["id"], "prompt_sha256": item["sha256"],
                        "output_sha256": hashlib.sha256(text.encode()).hexdigest(),
                        "answer": text.strip()[:120]})
            if (item["id"] + 1) % 20 == 0:
                print(f"  parity {item['id'] + 1}/{len(qs)}", flush=True)
    finally:
        out["parity_label"] = os.environ.get("PARITY_LABEL", args.parity_label)
        out["parity_items_requested"] = len(qs)
        out["cells"]["parity"] = {"items": res}
    return had_error

# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--url", default=os.environ.get("BENCH_URL", "http://127.0.0.1:8000/v1"))
    ap.add_argument("--model", required=True)
    ap.add_argument("--api-key-file", type=Path, default=None,
                    help="Path to a file containing the API key (otherwise reads BENCH_API_KEY)")
    ap.add_argument("--allow-insecure-http", action="store_true",
                    help="Allow sending API key over cleartext http:// to non-loopback hosts")
    ap.add_argument("--suite", choices=["speed", "sanity", "quality", "parity"],
                    default="speed")
    ap.add_argument("--tier", choices=["A", "B", "C"], default="A")
    ap.add_argument("--cells", default="")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--parity-items", type=int, default=20)
    ap.add_argument("--parity-label", default="arm")
    ap.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--retry-backoff", type=float, default=1.0)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.api_key_file is not None:
        try:
            key = args.api_key_file.read_text(encoding="utf-8").strip()
        except OSError as e:
            ap.error(f"failed to read --api-key-file {args.api_key_file}: {e}")
    else:
        key = os.environ.get("BENCH_API_KEY", "").strip()
    try:
        validate_url(args.url, key=key, allow_insecure_http=args.allow_insecure_http)
    except ValueError as exc:
        ap.error(f"invalid --url: {exc}")

    if args.retries < 0:
        print(f"error: --retries must be >= 0 (got {args.retries})", file=sys.stderr)
        return 1
    if args.retry_backoff < 0:
        print(f"error: --retry-backoff must be >= 0 (got {args.retry_backoff})", file=sys.stderr)
        return 1
    path = args.out / "results.json"

    corpus_reader = None
    try:
        out = load_results(path)
        if args.suite == "speed":
            corpus_reader = CorpusReader(args.corpus)
    except BenchInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    out.setdefault("schema", 1)
    out.setdefault("tool", "arc-b65-llm-bench/run_bench.py")
    out.setdefault("protocol", "xenithium-standard-v1")
    out.setdefault("model", args.model)
    out["sampling"] = ("server default" if args.suite == "speed"
                       else "temperature=0 (greedy)")
    out["timing_source"] = "client monotonic, streaming SSE, usage from include_usage"
    out.setdefault("suites", {})
    cur = {"suite": args.suite, "tier": args.tier, "n": args.n,
           "cache_state": "cold per measured run (unique entropy prefix)", "cells": {}}

    had_errors = False
    session = HttpSession()
    try:
        if args.suite == "speed":
            filt = set(args.cells.split(",")) if args.cells else None
            cells = tier_cells(
                args.tier,
                args.corpus,
                cells_filter=filt,
                corpus_reader=corpus_reader,
            )
            for name, (prompt, mt, exact) in cells.items():
                print(f"cell {name}", flush=True)
                cell = run_cell(
                    name, prompt, mt, args.n, key, args.url, args.model,
                    expect_exact=exact, retries=args.retries,
                    retry_backoff=args.retry_backoff,
                    allow_insecure_http=args.allow_insecure_http,
                    session=session,
                )
                cur["cells"][name] = cell
                if cell.get("n_error") or cell.get("warmup_error"):
                    had_errors = True
                save_checkpoint(path, out, args.suite, cur)
        elif args.suite == "sanity":
            had_errors = suite_sanity(args, key, cur, session=session)
        elif args.suite == "quality":
            had_errors = suite_quality(args, key, cur, session=session)
        else:
            had_errors = suite_parity(args, key, cur, session=session)
    except BenchInputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        if cur["cells"]:
            save_checkpoint(path, out, args.suite, cur)
            print(f"interrupted; saved partial results to {path}", file=sys.stderr, flush=True)
        else:
            print("interrupted before any results completed", file=sys.stderr, flush=True)
        return 130
    finally:
        session.close()

    save_checkpoint(path, out, args.suite, cur)
    print("saved", path, flush=True)
    return 1 if had_errors else 0

if __name__ == "__main__":
    sys.exit(main())
