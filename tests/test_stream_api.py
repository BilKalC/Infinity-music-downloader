#!/usr/bin/env python3
"""Offline tests for the v1.3.0 online preview API.

Covers ``GET|HEAD /api/stream?rid=&quality=`` (Range proxy) and
``/api/lyric?rid=`` (online LRC), plus the preserved ``/api/lyric?path=``
branch.

No real network is used: ``kuwo.resolve_track_url``, ``kuwo.get_lyric`` and
``server._open_stream_upstream`` are replaced with in-memory fakes. The tests
start their own in-process ``server.LocalServer`` on an ephemeral 127.0.0.1
port with a temporary ``out_dir`` and monkeypatched ``server.load_config``;
they never touch the running service, ``desktop/config.json`` or real music.
"""
from __future__ import annotations

import codecs
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import kuwo  # noqa: E402
import server  # noqa: E402

LEAK_TOKEN = "LEAK_TOKEN_9f3a"
UPSTREAM_HOST = "upstream.invalid"
MP3_URL = f"https://{UPSTREAM_HOST}/{LEAK_TOKEN}/audio.mp3?token={LEAK_TOKEN}"
FLAC_URL = f"https://{UPSTREAM_HOST}/{LEAK_TOKEN}/audio.flac?token={LEAK_TOKEN}"
MP3_DATA = bytes(((i * 37 + 11) % 256) for i in range(4096))
FLAC_DATA = bytes(((i * 53 + 7) % 256) for i in range(8192))
LRC_TEXT = (
    "[00:00.00]从前从前有个人爱你很久\n"
    "[00:05.50]但偏偏风渐渐把距离吹得好远\n"
)
LOCAL_LYRIC_TEXT = "[00:00.00]LOCAL LYRIC 仅用于 path 分支\n"
LOCAL_AUDIO = b"LOCAL-AUDIO-NOT-FOR-STREAM"


def make_headers(mapping: dict[str, str] | None = None) -> Message:
    msg = Message()
    for key, value in (mapping or {}).items():
        msg[key] = str(value)
    return msg


class TrackingFP(io.BytesIO):
    """BytesIO that records close(), used as HTTPError.fp."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.was_closed = False

    def close(self) -> None:
        self.was_closed = True
        super().close()


class FakeUpstream:
    """Minimal stand-in for the urllib response returned by _open_stream_upstream."""

    def __init__(self, data: bytes, *, status: int = 200, headers: dict | None = None,
                 chunk_limit: int | None = None):
        self.data = data
        self.status = status
        self.headers = make_headers(headers or {})
        self.chunk_limit = chunk_limit
        self._pos = 0
        self.closed = False
        self.read_calls = 0

    def getcode(self) -> int:
        return self.status

    def read(self, n: int = -1) -> bytes:
        self.read_calls += 1
        if self.closed:
            raise ValueError("read() on a closed upstream response")
        if n is None or n < 0:
            n = len(self.data) - self._pos
        if self.chunk_limit is not None:
            n = min(n, self.chunk_limit)
        chunk = self.data[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def fake_parse_range(value: str, total: int):
    """Independent single-range parser for the fake upstream.

    Returns None for no range, "invalid" for malformed/multi/unsatisfiable,
    otherwise (start, end). Mirrors a typical CDN honouring ``Range``.
    """
    if not value:
        return None
    text = value.strip()
    if not text.lower().startswith("bytes="):
        return "invalid"
    spec = text[6:].strip()
    if not spec or "," in spec:
        return "invalid"
    m = re.fullmatch(r"(\d*)-(\d*)", spec)
    if not m:
        return "invalid"
    start_s, end_s = m.groups()
    if not start_s and not end_s:
        return "invalid"
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0:
            return "invalid"
        start, end = max(0, total - suffix), total - 1
    elif not end_s:
        start, end = int(start_s), total - 1
    else:
        start, end = int(start_s), int(end_s)
    if start >= total or end < start:
        return "invalid"
    return start, min(end, total - 1)


class StreamApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_resolve = kuwo.resolve_track_url
        cls._orig_get_lyric = kuwo.get_lyric
        cls._orig_open_upstream = server._open_stream_upstream
        cls._orig_load_config = server.load_config

        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_stream_api_"))
        cls.out_dir = cls.tmp_root / "music"
        cls.out_dir.mkdir(parents=True, exist_ok=True)
        (cls.out_dir / "alpha.mp3").write_bytes(LOCAL_AUDIO)
        (cls.out_dir / "alpha.lrc").write_bytes(
            codecs.BOM_UTF8 + LOCAL_LYRIC_TEXT.encode("utf-8")
        )
        (cls.out_dir / "no_lyric.mp3").write_bytes(b"NO-LYRIC-AUDIO")
        (cls.out_dir / "notes.txt").write_bytes(b"not audio or lyric\n")
        (cls.out_dir / "keep.txt").write_bytes(b"sentinel: must stay untouched\n")
        cls.cfg = {"out_dir": str(cls.out_dir), "port": 0}
        cls.state: dict = {}
        cls.httpd = None
        cls.thread = None
        try:
            server.load_config = lambda: dict(cls.cfg)
            kuwo.resolve_track_url = cls._fake_resolve
            kuwo.get_lyric = cls._fake_get_lyric
            server._open_stream_upstream = cls._fake_open
            cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
            cls.port = cls.httpd.server_address[1]
            cls.thread = threading.Thread(
                target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
            )
            cls.thread.start()
        except Exception:
            cls._restore()
            cls._cleanup()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        cls._restore()
        cls._cleanup()

    @classmethod
    def _restore(cls) -> None:
        kuwo.resolve_track_url = cls._orig_resolve
        kuwo.get_lyric = cls._orig_get_lyric
        server._open_stream_upstream = cls._orig_open_upstream
        server.load_config = cls._orig_load_config

    @classmethod
    def _cleanup(cls) -> None:
        httpd = getattr(cls, "httpd", None)
        thread = getattr(cls, "thread", None)
        if httpd is not None:
            if thread is not None and thread.is_alive():
                try:
                    httpd.shutdown()
                except Exception:  # noqa: BLE001
                    pass
            try:
                httpd.server_close()
            except Exception:  # noqa: BLE001
                pass
            cls.httpd = None
        if thread is not None:
            thread.join(timeout=5)
            cls.thread = None
        tmp = getattr(cls, "tmp_root", None)
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)

    # -- fake network layer ----------------------------------------------
    @classmethod
    def _default_resolve(cls, rid: str, pref: str) -> dict:
        if pref == "flac":
            return {"url": FLAC_URL, "format": "flac", "bitrate": 2000,
                    "profile": "test", "raw": ""}
        return {"url": MP3_URL, "format": "mp3",
                "bitrate": 320 if pref == "mp3_320" else 128,
                "profile": "test", "raw": ""}

    @classmethod
    def _default_lyric(cls, rid: str):
        return ("从前从前有个人爱你很久", LRC_TEXT)

    @classmethod
    def _fake_resolve(cls, rid, pref="auto", *args, **kwargs):
        cls.state["resolve_calls"].append((str(rid), str(pref)))
        return cls.state["resolve_handler"](rid, pref)

    @classmethod
    def _fake_get_lyric(cls, rid):
        cls.state["lyric_calls"].append(str(rid))
        return cls.state["lyric_handler"](rid)

    @classmethod
    def _fake_open(cls, url, range_header=""):
        cls.state["open_calls"].append({"url": url, "range": range_header or ""})
        resp = cls.state["open_handler"](url, range_header or "")
        cls.state["upstreams"].append(resp)
        return resp

    @classmethod
    def _upstream_honor(cls, url: str, range_header: str) -> FakeUpstream:
        """CDN that honours single byte ranges and returns 416 otherwise."""
        data = FLAC_DATA if url == FLAC_URL else MP3_DATA
        total = len(data)
        if not range_header:
            return FakeUpstream(data, status=200, headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(total),
                "Accept-Ranges": "bytes",
            })
        rng = fake_parse_range(range_header, total)
        if rng == "invalid":
            fp = TrackingFP(("upstream invalid range " + LEAK_TOKEN).encode("utf-8"))
            cls.state["http_error_fps"].append(fp)
            raise urllib.error.HTTPError(
                url, 416, "Requested Range Not Satisfiable",
                make_headers({"Content-Type": "text/plain",
                              "Content-Range": f"bytes */{total}"}),
                fp,
            )
        start, end = rng
        body = data[start:end + 1]
        return FakeUpstream(body, status=206, headers={
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(body)),
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Accept-Ranges": "bytes",
        })

    @classmethod
    def _upstream_ignore_range(cls, url: str, range_header: str) -> FakeUpstream:
        """CDN that ignores Range and always returns 200 + full Content-Length."""
        data = FLAC_DATA if url == FLAC_URL else MP3_DATA
        return FakeUpstream(data, status=200, headers={
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
        })

    @classmethod
    def _upstream_no_length(cls, url: str, range_header: str) -> FakeUpstream:
        """CDN response with neither Content-Length nor usable range support."""
        data = FLAC_DATA if url == FLAC_URL else MP3_DATA
        return FakeUpstream(data, status=200, headers={
            "Content-Type": "application/octet-stream",
        })

    def setUp(self) -> None:
        type(self).state = {
            "resolve_calls": [],
            "lyric_calls": [],
            "open_calls": [],
            "upstreams": [],
            "http_error_fps": [],
            "resolve_handler": type(self)._default_resolve,
            "lyric_handler": type(self)._default_lyric,
            "open_handler": type(self)._upstream_honor,
        }

    # -- HTTP helpers -----------------------------------------------------
    def get(self, path: str, headers: dict[str, str] | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, body
        finally:
            conn.close()

    def raw_request(self, method: str, path: str, headers: dict[str, str] | None = None):
        """Raw HTTP/1.1 request with Connection: close; exposes any HEAD body."""
        lines = [
            f"{method} {path} HTTP/1.1",
            f"Host: 127.0.0.1:{self.port}",
            "Connection: close",
        ]
        for key, value in (headers or {}).items():
            lines.append(f"{key}: {value}")
        payload = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        chunks: list[bytes] = []
        with socket.create_connection(("127.0.0.1", self.port), timeout=15) as sock:
            sock.sendall(payload)
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        raw = b"".join(chunks)
        head, sep, rest = raw.partition(b"\r\n\r\n")
        self.assertTrue(sep, f"malformed HTTP response: {raw[:200]!r}")
        head_lines = head.decode("iso-8859-1").split("\r\n")
        status_parts = head_lines[0].split()
        self.assertGreaterEqual(len(status_parts), 2, head_lines[0])
        status = int(status_parts[1])
        hdrs: dict[str, str] = {}
        for line in head_lines[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                hdrs[key.strip().lower()] = value.strip()
        return status, hdrs, rest

    @staticmethod
    def _ctype_base(hdrs) -> str:
        return hdrs.get("content-type", "").split(";")[0].strip().lower()

    def assert_no_url_leak(self, hdrs, body: bytes) -> None:
        header_text = json.dumps(hdrs, ensure_ascii=False)
        self.assertNotIn(LEAK_TOKEN, header_text)
        self.assertNotIn(UPSTREAM_HOST, header_text)
        self.assertNotIn("http://", header_text)
        self.assertNotIn("https://", header_text)
        self.assertNotIn(LEAK_TOKEN.encode("utf-8"), body)
        self.assertNotIn(UPSTREAM_HOST.encode("utf-8"), body)

    def assert_json_error(self, status, hdrs, body, expected_status: int, *,
                          contains: str | None = None):
        self.assertEqual(status, expected_status, body[:400])
        self.assertIn("application/json", hdrs.get("content-type", "").lower())
        self.assert_no_url_leak(hdrs, body)
        text = body.decode("utf-8")
        data = json.loads(text)
        self.assertIs(data.get("ok"), False)
        self.assertIsInstance(data.get("error"), str)
        self.assertTrue(data["error"].strip())
        for token in (LEAK_TOKEN, UPSTREAM_HOST, "http://", "https://",
                      "Traceback", 'File "', str(self.out_dir), str(self.tmp_root)):
            self.assertNotIn(token, text, f"error body leaked {token!r}: {text[:300]}")
        if contains:
            self.assertIn(contains.lower(), data["error"].lower(), data)
        return data

    def assert_416(self, status, hdrs, body, total: int | None) -> None:
        self.assertEqual(status, 416, body[:200])
        if total is None:
            # Total length is unknown (upstream ignored the probe range).
            self.assertNotIn("content-range", hdrs)
        else:
            self.assertEqual(hdrs.get("content-range"), f"bytes */{total}")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(body, b"")
        self.assert_no_url_leak(hdrs, body)

    def wait_for(self, predicate, timeout: float = 3.0, interval: float = 0.01) -> bool:
        """Poll until predicate() is true.

        The server may close the upstream/HTTPError in a ``finally`` block just
        after the response bytes reach the client, so closure checks must not
        assume the server thread has already run its cleanup.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(interval)
        return bool(predicate())

    def assert_all_upstreams_closed(self) -> None:
        self.assertTrue(self.state["upstreams"], "no upstream response was opened")
        for resp in self.state["upstreams"]:
            self.assertTrue(self.wait_for(lambda r=resp: r.closed),
                            "upstream response was not closed")

    def snapshot_out_dir(self) -> dict:
        result = {}
        for path in sorted(self.out_dir.rglob("*")):
            rel = str(path.relative_to(self.out_dir))
            if path.is_file():
                result[rel] = (
                    path.stat().st_size,
                    path.stat().st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            else:
                result[rel] = "dir"
        return result

    def snapshot_jobs(self):
        jobs = getattr(server, "JOBS", {})
        return sorted(jobs.keys())

    def snapshot_config(self):
        cfg_path = getattr(server, "CONFIG_PATH", None)
        if cfg_path is not None and Path(cfg_path).exists():
            st = Path(cfg_path).stat()
            return (st.st_size, st.st_mtime_ns)
        return None

    def assert_read_only(self, before_tree, before_jobs, before_cfg, before_jobs_api) -> None:
        self.assertEqual(self.snapshot_out_dir(), before_tree, "stream API wrote to out_dir")
        self.assertEqual(self.snapshot_jobs(), before_jobs, "stream API created/changed a Job")
        self.assertEqual(self.snapshot_config(), before_cfg, "stream API touched config.json")
        status, _hdrs, body = self.get("/api/jobs")
        self.assertEqual(status, 200)
        ids = sorted(j["id"] for j in json.loads(body.decode("utf-8")).get("jobs", []))
        self.assertEqual(ids, before_jobs_api, "/api/jobs changed during stream request")

    # -- tests: /api/stream 200 ------------------------------------------
    def test_stream_200_full_mp3_default_quality(self):
        before_tree = self.snapshot_out_dir()
        before_jobs = self.snapshot_jobs()
        before_cfg = self.snapshot_config()
        status, _h, jobs_body = self.get("/api/jobs")
        self.assertEqual(status, 200)
        before_jobs_api = sorted(j["id"] for j in json.loads(jobs_body.decode("utf-8"))["jobs"])

        status, hdrs, body = self.get("/api/stream?rid=228908")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-length"), str(len(MP3_DATA)))
        self.assertEqual(body, MP3_DATA)
        self.assert_no_url_leak(hdrs, body)
        self.assertEqual(self.state["resolve_calls"], [("228908", "mp3_128")])
        self.assertEqual(self.state["open_calls"],
                         [{"url": MP3_URL, "range": ""}])
        self.assert_all_upstreams_closed()

        # An explicitly blank quality also falls back to the mp3_128 default.
        status, hdrs, body = self.get("/api/stream?rid=228908&quality=")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, MP3_DATA)
        self.assertEqual(self.state["resolve_calls"][-1], ("228908", "mp3_128"))
        self.assert_all_upstreams_closed()

        self.assert_read_only(before_tree, before_jobs, before_cfg, before_jobs_api)

    def test_stream_200_full_flac_and_quality_forwarding(self):
        cases = [
            ("flac", FLAC_DATA, "audio/flac", FLAC_URL, "flac"),
            ("mp3_320", MP3_DATA, "audio/mpeg", MP3_URL, "mp3_320"),
        ]
        for quality, expected_data, expected_ctype, expected_url, expected_pref in cases:
            with self.subTest(quality=quality):
                self.setUp()
                status, hdrs, body = self.get(
                    f"/api/stream?rid=228908&quality={quality}"
                )
                self.assertEqual(status, 200, body[:200])
                # Upstream sent application/octet-stream; backend normalises it.
                self.assertEqual(self._ctype_base(hdrs), expected_ctype)
                self.assertEqual(hdrs.get("accept-ranges"), "bytes")
                self.assertEqual(hdrs.get("content-length"), str(len(expected_data)))
                self.assertEqual(body, expected_data)
                self.assert_no_url_leak(hdrs, body)
                self.assertEqual(self.state["resolve_calls"], [("228908", expected_pref)])
                self.assertEqual(self.state["open_calls"],
                                 [{"url": expected_url, "range": ""}])
                self.assert_all_upstreams_closed()

    # -- tests: /api/stream 206 ------------------------------------------
    def test_stream_206_range_honored_by_upstream(self):
        total = len(MP3_DATA)
        cases = [
            ("bytes=0-99", 0, 99),
            ("bytes=100-", 100, total - 1),
            ("bytes=-50", total - 50, total - 1),
        ]
        for range_value, start, end in cases:
            with self.subTest(range=range_value):
                self.setUp()
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assertEqual(status, 206, body[:200])
                self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
                self.assertEqual(hdrs.get("accept-ranges"), "bytes")
                self.assertEqual(hdrs.get("content-range"),
                                 f"bytes {start}-{end}/{total}")
                self.assertEqual(hdrs.get("content-length"), str(end - start + 1))
                self.assertEqual(body, MP3_DATA[start:end + 1])
                self.assert_no_url_leak(hdrs, body)
                self.assertEqual(self.state["open_calls"][-1]["range"], range_value)
                self.assert_all_upstreams_closed()

        # FLAC keeps audio/flac on 206 as well.
        self.setUp()
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=flac", headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(status, 206, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/flac")
        self.assertEqual(hdrs.get("content-range"), f"bytes 10-19/{len(FLAC_DATA)}")
        self.assertEqual(hdrs.get("content-length"), "10")
        self.assertEqual(body, FLAC_DATA[10:20])
        self.assert_all_upstreams_closed()

    def test_stream_206_fallback_when_upstream_ignores_range(self):
        self.state["open_handler"] = self._upstream_ignore_range
        total = len(MP3_DATA)
        cases = [
            ("bytes=0-99", 0, 99),
            ("bytes=100-", 100, total - 1),
            ("bytes=-50", total - 50, total - 1),
            ("bytes=0-0", 0, 0),
        ]
        for range_value, start, end in cases:
            with self.subTest(range=range_value):
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assertEqual(status, 206, body[:200])
                self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
                self.assertEqual(hdrs.get("accept-ranges"), "bytes")
                self.assertEqual(hdrs.get("content-range"),
                                 f"bytes {start}-{end}/{total}")
                self.assertEqual(hdrs.get("content-length"), str(end - start + 1))
                self.assertEqual(body, MP3_DATA[start:end + 1])
                self.assert_no_url_leak(hdrs, body)
                self.assertEqual(self.state["open_calls"][-1]["range"], range_value)
                self.assert_all_upstreams_closed()
                self.assertLessEqual(
                    self.state["upstreams"][-1].read_calls, 4,
                    "fallback skip/read should use large chunks, not tiny ones",
                )
        # FLAC fallback slice.
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=flac", headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(status, 206, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/flac")
        self.assertEqual(hdrs.get("content-range"), f"bytes 10-19/{len(FLAC_DATA)}")
        self.assertEqual(body, FLAC_DATA[10:20])
        self.assert_all_upstreams_closed()
        self.assertLessEqual(self.state["upstreams"][-1].read_calls, 4)

    def test_stream_fallback_near_eof_is_chunked(self):
        """Suffix/near-EOF ranges with an ignoring upstream must not degrade
        into 50-byte upstream reads (regression: skip chunk was capped by
        ``remaining``)."""
        big = bytes(((i * 29 + 5) % 256) for i in range(2 * 1024 * 1024))
        total = len(big)

        def handler(url, rng):
            return FakeUpstream(big, status=200, headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(total),
            })

        cases = [
            ("bytes=-50", total - 50, total - 1),
            ("bytes=2097100-2097149", 2097100, 2097149),
            ("bytes=1048576-1048625", 1048576, 1048625),
        ]
        for range_value, start, end in cases:
            with self.subTest(range=range_value):
                self.setUp()
                self.state["open_handler"] = handler
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assertEqual(status, 206, body[:200])
                self.assertEqual(hdrs.get("content-range"),
                                 f"bytes {start}-{end}/{total}")
                self.assertEqual(hdrs.get("content-length"), str(end - start + 1))
                self.assertEqual(body, big[start:end + 1])
                resp = self.state["upstreams"][-1]
                # 2 MB is skipped in 64 KiB chunks: <= 33 upstream reads.
                self.assertLessEqual(
                    resp.read_calls, 40,
                    f"near-EOF fallback read used {resp.read_calls} upstream reads",
                )
                self.assertTrue(self.wait_for(lambda r=resp: r.closed))

    def test_stream_416_when_upstream_range_not_satisfiable(self):
        total = len(MP3_DATA)
        # Syntactically valid ranges are forwarded; a 416 from the upstream is
        # relayed with bytes */total from its Content-Range.
        for range_value in ("bytes=5000-6000", "bytes=4096-", "bytes=100-50"):
            with self.subTest(upstream_http_error=range_value):
                self.setUp()
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assert_416(status, hdrs, body, total)
                self.assertEqual(self.state["open_calls"][-1]["range"], range_value)
                self.assertEqual(self.state["upstreams"], [])
                self.assertTrue(self.state["http_error_fps"], "HTTPError not closed")
                fp = self.state["http_error_fps"][-1]
                self.assertTrue(self.wait_for(lambda: fp.was_closed),
                                "HTTPError response was not closed")

        # Multi-range is rejected before contacting the upstream audio range:
        # the backend probes bytes=0-0 to learn the total for the 416 header.
        self.setUp()
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128",
            headers={"Range": "bytes=0-1,4-5"},
        )
        self.assert_416(status, hdrs, body, total)
        self.assertEqual([c["range"] for c in self.state["open_calls"]], ["bytes=0-0"])
        self.assertEqual(len(self.state["upstreams"]), 1, "only the 0-0 probe was opened")
        self.assert_all_upstreams_closed()

        # An upstream returning status 416 as a normal response is also relayed.
        self.setUp()
        self.state["open_handler"] = lambda url, rng: FakeUpstream(
            b"", status=416,
            headers={"Content-Type": "text/plain",
                     "Content-Range": f"bytes */{total}"},
        )
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128",
            headers={"Range": "bytes=5000-6000"},
        )
        self.assert_416(status, hdrs, body, total)
        self.assert_all_upstreams_closed()

        # Upstream 416 without Content-Range: the backend probes total length
        # with a one-byte Range request, then still reports bytes */total.
        self.setUp()

        def handler_416_without_content_range(url, rng):
            if rng == "bytes=0-0":
                return self._upstream_honor(url, rng)
            fp = TrackingFP(b"416 without content-range")
            self.state["http_error_fps"].append(fp)
            raise urllib.error.HTTPError(
                url, 416, "Range Not Satisfiable",
                make_headers({"Content-Type": "text/plain"}), fp,
            )

        self.state["open_handler"] = handler_416_without_content_range
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128",
            headers={"Range": "bytes=5000-6000"},
        )
        self.assert_416(status, hdrs, body, total)
        self.assertEqual([c["range"] for c in self.state["open_calls"]],
                         ["bytes=5000-6000", "bytes=0-0"])
        fp = self.state["http_error_fps"][-1]
        self.assertTrue(self.wait_for(lambda: fp.was_closed))
        self.assert_all_upstreams_closed()

    def test_stream_206_upstream_omits_length_or_range_header(self):
        # A 206 without Content-Length still gets an exact Content-Length
        # derived from its Content-Range.
        self.state["open_handler"] = lambda url, rng: FakeUpstream(
            MP3_DATA[:100], status=206,
            headers={"Content-Type": "application/octet-stream",
                     "Content-Range": f"bytes 0-99/{len(MP3_DATA)}"},
        )
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128", headers={"Range": "bytes=0-99"}
        )
        self.assertEqual(status, 206, body[:200])
        self.assertEqual(hdrs.get("content-length"), "100")
        self.assertEqual(hdrs.get("content-range"), f"bytes 0-99/{len(MP3_DATA)}")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(body, MP3_DATA[:100])
        self.assert_all_upstreams_closed()

        # A malformed upstream 206 without Content-Range cannot be relayed.
        self.setUp()
        self.state["open_handler"] = lambda url, rng: FakeUpstream(
            MP3_DATA[:100], status=206,
            headers={"Content-Type": "application/octet-stream",
                     "Content-Length": "100"},
        )
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128", headers={"Range": "bytes=0-99"}
        )
        self.assert_json_error(status, hdrs, body, 502, contains="试听")
        self.assert_all_upstreams_closed()

    def test_stream_invalid_range_with_ignoring_upstream_returns_416(self):
        self.state["open_handler"] = self._upstream_ignore_range
        total = len(MP3_DATA)
        # Valid syntax but unsatisfiable: forwarded; upstream ignores Range and
        # returns 200+CL, so the backend's own slice parser produces 416 with
        # bytes */total.
        for range_value in ("bytes=4096-", "bytes=5000-6000",
                            "bytes=100-50", "bytes=-0"):
            with self.subTest(range=range_value):
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assert_416(status, hdrs, body, total)
                self.assertEqual(self.state["open_calls"][-1]["range"], range_value)
                self.assert_all_upstreams_closed()
        # Malformed / multi-range / unknown unit: rejected before opening the
        # upstream range; only a bytes=0-0 probe is attempted. Because this
        # fake upstream ignores Range (200 without Content-Range), total stays
        # unknown and the 416 response carries no Content-Range header.
        for range_value in ("bytes=0-1,4-5", "bytes=abc", "bytes=", "items=0-1"):
            with self.subTest(syntax_invalid=range_value):
                self.setUp()
                self.state["open_handler"] = self._upstream_ignore_range
                status, hdrs, body = self.get(
                    "/api/stream?rid=228908&quality=mp3_128",
                    headers={"Range": range_value},
                )
                self.assert_416(status, hdrs, body, None)
                self.assertEqual([c["range"] for c in self.state["open_calls"]],
                                 ["bytes=0-0"])
                self.assert_all_upstreams_closed()

    def test_stream_unknown_upstream_length(self):
        self.state["open_handler"] = self._upstream_no_length
        # No Range: stream until close when upstream gives no Content-Length.
        status, hdrs, body = self.get("/api/stream?rid=228908&quality=mp3_128")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertNotIn("content-length", hdrs)
        self.assertEqual(body, MP3_DATA)
        self.assert_all_upstreams_closed()

        # Range without an upstream length cannot be sliced -> explicit 502.
        status, hdrs, body = self.get(
            "/api/stream?rid=228908&quality=mp3_128",
            headers={"Range": "bytes=0-99"},
        )
        self.assert_json_error(status, hdrs, body, 502, contains="试听")
        self.assert_all_upstreams_closed()

    # -- tests: /api/stream errors / params -------------------------------
    def test_stream_param_validation_400(self):
        cases = [
            ("/api/stream", "rid"),
            ("/api/stream?rid=", "rid"),
            ("/api/stream?rid=%20%20", "rid"),
            ("/api/stream?rid", "rid"),
            ("/api/stream?rid=228908&quality=mp3_64", "quality"),
            ("/api/stream?rid=228908&quality=auto", "quality"),
            ("/api/stream?rid=228908&quality=wav", "quality"),
            ("/api/stream?rid=228908&quality=flac_2000", "quality"),
        ]
        for url, word in cases:
            with self.subTest(url=url):
                status, hdrs, body = self.get(url)
                self.assert_json_error(status, hdrs, body, 400, contains=word)
        self.assertEqual(self.state["resolve_calls"], [])
        self.assertEqual(self.state["open_calls"], [])
        self.assertEqual(self.state["upstreams"], [])

    def test_stream_resolve_failure_502_no_leak(self):
        def raise_kuwo(rid, pref):
            raise kuwo.KuwoError(
                f"no download url for rid={rid} fmt=mp3: raw=https://{UPSTREAM_HOST}/{LEAK_TOKEN}/x"
            )

        def raise_generic(rid, pref):
            raise RuntimeError(f"boom https://{UPSTREAM_HOST}/{LEAK_TOKEN}/x")

        handlers = [
            ("kuwo-error", raise_kuwo),
            ("generic-error", raise_generic),
            ("empty-dict", lambda rid, pref: {}),
            ("empty-url", lambda rid, pref: {"url": "", "format": "mp3"}),
            ("none", lambda rid, pref: None),
        ]
        before_tree = self.snapshot_out_dir()
        before_jobs = self.snapshot_jobs()
        before_cfg = self.snapshot_config()
        status, _h, jobs_body = self.get("/api/jobs")
        before_jobs_api = sorted(j["id"] for j in json.loads(jobs_body.decode("utf-8"))["jobs"])
        for label, handler in handlers:
            with self.subTest(case=label):
                self.state["resolve_handler"] = handler
                self.state["open_calls"].clear()
                self.state["upstreams"].clear()
                status, hdrs, body = self.get("/api/stream?rid=228908&quality=mp3_128")
                self.assert_json_error(status, hdrs, body, 502, contains="试听")
                self.assertEqual(self.state["open_calls"], [])
                self.assertEqual(self.state["upstreams"], [])
        self.assert_read_only(before_tree, before_jobs, before_cfg, before_jobs_api)

    def test_stream_upstream_failures_502_no_leak(self):
        def raise_urlerror(url, rng):
            raise urllib.error.URLError(
                f"connection refused https://{UPSTREAM_HOST}/{LEAK_TOKEN}"
            )

        def raise_timeout(url, rng):
            raise TimeoutError(f"timed out reading https://{UPSTREAM_HOST}/{LEAK_TOKEN}")

        def raise_oserror(url, rng):
            raise OSError(f"connection reset https://{UPSTREAM_HOST}/{LEAK_TOKEN}")

        def raise_http(code: int):
            def handler(url, rng):
                fp = TrackingFP((f"upstream body {LEAK_TOKEN}").encode("utf-8"))
                self.state["http_error_fps"].append(fp)
                raise urllib.error.HTTPError(
                    url, code, "upstream failure",
                    make_headers({
                        "Content-Type": "text/plain",
                        "Location": f"https://{UPSTREAM_HOST}/{LEAK_TOKEN}",
                    }),
                    fp,
                )
            return handler

        def return_status(code: int):
            def handler(url, rng):
                return FakeUpstream(
                    (f"upstream error {LEAK_TOKEN}").encode("utf-8"),
                    status=code,
                    headers={"Content-Type": "text/plain",
                             "Location": f"https://{UPSTREAM_HOST}/{LEAK_TOKEN}"},
                )
            return handler

        cases = [
            ("urlerror", raise_urlerror),
            ("timeout", raise_timeout),
            ("oserror", raise_oserror),
            ("http-403", raise_http(403)),
            ("http-404", raise_http(404)),
            ("http-500", raise_http(500)),
            ("status-403", return_status(403)),
            ("status-500", return_status(500)),
        ]
        before_tree = self.snapshot_out_dir()
        before_jobs = self.snapshot_jobs()
        before_cfg = self.snapshot_config()
        status, _h, jobs_body = self.get("/api/jobs")
        before_jobs_api = sorted(j["id"] for j in json.loads(jobs_body.decode("utf-8"))["jobs"])
        for label, handler in cases:
            with self.subTest(case=label):
                self.setUp()
                self.state["open_handler"] = handler
                status, hdrs, body = self.get("/api/stream?rid=228908&quality=mp3_128")
                self.assert_json_error(status, hdrs, body, 502, contains="试听")
                if self.state["upstreams"]:
                    self.assert_all_upstreams_closed()
                if self.state["http_error_fps"]:
                    fp = self.state["http_error_fps"][-1]
                    self.assertTrue(self.wait_for(lambda: fp.was_closed),
                                    "HTTPError response was not closed")
        self.assert_read_only(before_tree, before_jobs, before_cfg, before_jobs_api)

    # -- tests: HEAD / abort ----------------------------------------------
    def test_stream_head_headers_and_no_body(self):
        # Upstream honours the internal Range: bytes=0-0 probe.
        status, hdrs, body = self.raw_request(
            "HEAD", "/api/stream?rid=228908&quality=mp3_128"
        )
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-length"), str(len(MP3_DATA)))
        self.assertEqual(body, b"", "HEAD /api/stream must not carry a body")
        self.assert_all_upstreams_closed()

        # Upstream ignores Range and returns 200 + full Content-Length.
        self.setUp()
        self.state["open_handler"] = self._upstream_ignore_range
        status, hdrs, body = self.raw_request(
            "HEAD", "/api/stream?rid=228908&quality=mp3_128"
        )
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(hdrs.get("content-length"), str(len(MP3_DATA)))
        self.assertEqual(body, b"")
        self.assert_all_upstreams_closed()

        # FLAC total length and MIME type.
        self.setUp()
        status, hdrs, body = self.raw_request(
            "HEAD", "/api/stream?rid=228908&quality=flac"
        )
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/flac")
        self.assertEqual(hdrs.get("content-length"), str(len(FLAC_DATA)))
        self.assertEqual(body, b"")
        self.assert_all_upstreams_closed()

        # Invalid params on HEAD still yield JSON error headers, without body.
        resolve_before = list(self.state["resolve_calls"])
        status, hdrs, body = self.raw_request("HEAD", "/api/stream")
        self.assertEqual(status, 400, body[:200])
        self.assertIn("application/json", hdrs.get("content-type", "").lower())
        self.assertEqual(body, b"")
        self.assertEqual(self.state["resolve_calls"], resolve_before)

    def test_stream_client_abort_closes_upstream(self):
        big = bytes(((i * 17 + 3) % 256) for i in range(2 * 1024 * 1024))

        def handler(url, rng):
            return FakeUpstream(
                big, status=200, chunk_limit=8192,
                headers={"Content-Type": "application/octet-stream",
                         "Content-Length": str(len(big))},
            )

        self.state["open_handler"] = handler
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            sock.sendall(
                b"GET /api/stream?rid=228908&quality=mp3_128 HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\nConnection: close\r\n\r\n"
            )
            first = sock.recv(4096)
            self.assertTrue(first, "no response bytes before abort")
        finally:
            sock.close()
        self.assertTrue(self.state["upstreams"], "upstream was never opened")
        resp = self.state["upstreams"][-1]
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and not resp.closed:
            time.sleep(0.02)
        self.assertTrue(resp.closed, "upstream not closed after client abort")
        # The server must stay healthy for the next request.
        self.state["open_handler"] = self._upstream_honor
        status, hdrs, body = self.get("/api/stream?rid=228908&quality=mp3_128")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, MP3_DATA)
        self.assert_all_upstreams_closed()

    # -- tests: /api/lyric?rid= -------------------------------------------
    def test_online_lyric_rid_returns_lrc(self):
        status, hdrs, body = self.get("/api/lyric?rid=228908")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "text/plain")
        self.assertEqual(hdrs.get("content-type", "").lower().replace(" ", ""),
                         "text/plain;charset=utf-8")
        self.assertEqual(hdrs.get("content-length"), str(len(LRC_TEXT.encode("utf-8"))))
        self.assertEqual(body, LRC_TEXT.encode("utf-8"))
        self.assertEqual(self.state["lyric_calls"], ["228908"])
        self.assertEqual(self.state["resolve_calls"], [])
        self.assertEqual(self.state["open_calls"], [])
        self.assert_no_url_leak(hdrs, body)

    def test_online_lyric_no_lyric_returns_empty_200(self):
        for label, handler in (
            ("empty-strings", lambda rid: ("", "")),
            ("none-lrc", lambda rid: ("raw only", None)),
        ):
            with self.subTest(case=label):
                self.state["lyric_calls"].clear()
                self.state["lyric_handler"] = handler
                status, hdrs, body = self.get("/api/lyric?rid=228908")
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(body, b"")
                self.assertEqual(hdrs.get("content-length"), "0")
                self.assertEqual(hdrs.get("content-type", "").lower().replace(" ", ""),
                                 "text/plain;charset=utf-8")
                self.assertEqual(self.state["lyric_calls"], ["228908"])
                self.assertEqual(self.state["resolve_calls"], [])
                self.assertEqual(self.state["open_calls"], [])

    def test_online_lyric_param_and_branch_priority(self):
        # Empty/blank rid takes the online branch and fails with 400, never
        # falling back to the local ?path= branch.
        for url in (
            "/api/lyric?rid=",
            "/api/lyric?rid=%20%20",
            "/api/lyric?rid",
            "/api/lyric?rid=&path=alpha.mp3",
            "/api/lyric?rid=%20&path=alpha.lrc",
        ):
            with self.subTest(empty_rid=url):
                status, hdrs, body = self.get(url)
                self.assert_json_error(status, hdrs, body, 400, contains="rid")
        self.assertEqual(self.state["lyric_calls"], [])
        self.assertEqual(self.state["resolve_calls"], [])
        self.assertEqual(self.state["open_calls"], [])

        # rid wins over path when both are supplied (even an unsafe path).
        for url in (
            "/api/lyric?rid=228908&path=alpha.mp3",
            "/api/lyric?rid=228908&path=../secret.mp3",
            "/api/lyric?rid=228908&path=notes.txt",
        ):
            with self.subTest(rid_wins=url):
                status, hdrs, body = self.get(url)
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(body, LRC_TEXT.encode("utf-8"))
                self.assertEqual(self.state["lyric_calls"][-1], "228908")
        self.assertNotIn(LOCAL_LYRIC_TEXT.encode("utf-8"), body)

    def test_online_lyric_upstream_failure_502_no_leak(self):
        def raise_kuwo(rid):
            raise kuwo.KuwoError(
                f"getlyric failed: https://{UPSTREAM_HOST}/{LEAK_TOKEN}/lyric"
            )

        def raise_generic(rid):
            raise RuntimeError(f"boom https://{UPSTREAM_HOST}/{LEAK_TOKEN}/lyric")

        def raise_timeout(rid):
            raise TimeoutError(f"timed out https://{UPSTREAM_HOST}/{LEAK_TOKEN}/lyric")

        handlers = [
            ("kuwo-error", raise_kuwo),
            ("generic-error", raise_generic),
            ("timeout", raise_timeout),
            ("malformed-none", lambda rid: None),
            ("malformed-short", lambda rid: ("only-raw",)),
        ]
        before_tree = self.snapshot_out_dir()
        before_jobs = self.snapshot_jobs()
        before_cfg = self.snapshot_config()
        status, _h, jobs_body = self.get("/api/jobs")
        before_jobs_api = sorted(j["id"] for j in json.loads(jobs_body.decode("utf-8"))["jobs"])
        for label, handler in handlers:
            with self.subTest(case=label):
                self.setUp()
                self.state["lyric_handler"] = handler
                status, hdrs, body = self.get("/api/lyric?rid=228908")
                self.assert_json_error(status, hdrs, body, 502, contains="试听")
                self.assertEqual(self.state["lyric_calls"], ["228908"])
                self.assertEqual(self.state["resolve_calls"], [])
                self.assertEqual(self.state["open_calls"], [])
        self.assert_read_only(before_tree, before_jobs, before_cfg, before_jobs_api)

    def test_lyric_path_branch_preserved(self):
        expected = LOCAL_LYRIC_TEXT.encode("utf-8")
        for rel in ("alpha.mp3", "alpha.lrc"):
            with self.subTest(path=rel):
                status, hdrs, body = self.get(
                    "/api/lyric?path=" + urllib.parse.quote(rel, safe="")
                )
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(hdrs.get("content-type", "").lower().replace(" ", ""),
                                 "text/plain;charset=utf-8")
                self.assertEqual(body, expected)
                self.assertFalse(body.startswith(codecs.BOM_UTF8))
        # Existing audio without same-name .lrc -> 200 empty.
        status, hdrs, body = self.get("/api/lyric?path=no_lyric.mp3")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, b"")
        self.assertEqual(hdrs.get("content-length"), "0")
        # Unsafe paths / wrong extension still 400 on the local branch.
        for rel in ("../secret.mp3", r"..\..\Windows\win.ini",
                    r"E:\Apps\InfinityMusicDownloader\sample.mp3",
                    "C:/secret.lrc", "notes.txt"):
            with self.subTest(bad_path=rel):
                status, hdrs, body = self.get(
                    "/api/lyric?path=" + urllib.parse.quote(rel, safe="")
                )
                self.assert_json_error(status, hdrs, body, 400)
        self.assertEqual(self.state["lyric_calls"], [], "path branch called get_lyric")
        self.assertEqual(self.state["resolve_calls"], [])
        self.assertEqual(self.state["open_calls"], [])

    # -- tests: read-only guarantee across the whole surface ---------------
    def test_stream_surface_is_read_only(self):
        before_tree = self.snapshot_out_dir()
        before_jobs = self.snapshot_jobs()
        before_cfg = self.snapshot_config()
        status, _h, jobs_body = self.get("/api/jobs")
        self.assertEqual(status, 200)
        before_jobs_api = sorted(j["id"] for j in json.loads(jobs_body.decode("utf-8"))["jobs"])

        requests = [
            ("/api/stream?rid=228908", None),
            ("/api/stream?rid=228908&quality=flac", None),
            ("/api/stream?rid=228908&quality=mp3_128", {"Range": "bytes=0-99"}),
            ("/api/stream?rid=228908&quality=mp3_128", {"Range": "bytes=5000-6000"}),
            ("/api/stream?rid=228908&quality=mp3_128", {"Range": "bytes=0-1,4-5"}),
            ("/api/stream?rid=228908&quality=bad", None),
            ("/api/stream", None),
            ("/api/lyric?rid=228908", None),
            ("/api/lyric?rid=", None),
            ("/api/lyric?path=alpha.mp3", None),
            ("/api/lyric?path=alpha.lrc", None),
        ]
        for url, headers in requests:
            with self.subTest(url=url, headers=headers):
                status, _hdrs, _body = self.get(url, headers=headers)
                self.assertIn(status, (200, 206, 400, 416, 502), url)
        self.assert_read_only(before_tree, before_jobs, before_cfg, before_jobs_api)


if __name__ == "__main__":
    unittest.main(verbosity=2)
