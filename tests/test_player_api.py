#!/usr/bin/env python3
"""Offline tests for the v1.3.0 local player API.

Covers ``/api/library``, ``/api/audio`` (200/206/416/HEAD, exact byte
slices, Content-Type), ``/api/lyric?path=`` and the vendored static assets
against a temporary ``out_dir``.
The tests start their own in-process ``server.LocalServer`` on an ephemeral
127.0.0.1 port, monkeypatch ``server.load_config``, and never touch the
running service, ``desktop/config.json`` or real music files.
"""
from __future__ import annotations

import codecs
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import server  # noqa: E402

AUDIO_MIME = {
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "aac": "audio/aac",
}

# Recursive fixture tracks, in the order required by the contract:
# folder then filename, case-insensitive.  Folder "" (root) sorts first;
# Chinese folder names sort by code point under lower()/casefold().
EXPECTED_ORDER = [
    "alpha.mp3",
    "Zebra.mp3",
    "Deep/Nested/深藏 - 歌手.mp3",
    "七里香 - 周杰伦/01 七里香 - 周杰伦.m4a",
    "七里香 - 周杰伦/02 借口 - 周杰伦.ogg",
    "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3",
    "叶惠美 - 周杰伦/04 以父之名 - 周杰伦.flac",
    "纯音乐/前奏 - 变奏 - 歌手.aac",
    "纯音乐/纯音乐.wav",
]

# path -> (folder, album, title, artist, ext, has_lyric, lyric_path)
EXPECTED_META = {
    "alpha.mp3": ("", "本地曲库", "alpha", "", "mp3", True, "alpha.lrc"),
    "Zebra.mp3": ("", "本地曲库", "Zebra", "", "mp3", False, None),
    "Deep/Nested/深藏 - 歌手.mp3": ("Deep/Nested", "Nested", "深藏", "歌手", "mp3", False, None),
    "七里香 - 周杰伦/01 七里香 - 周杰伦.m4a": (
        "七里香 - 周杰伦", "七里香 - 周杰伦", "七里香", "周杰伦", "m4a", True,
        "七里香 - 周杰伦/01 七里香 - 周杰伦.lrc",
    ),
    "七里香 - 周杰伦/02 借口 - 周杰伦.ogg": (
        "七里香 - 周杰伦", "七里香 - 周杰伦", "借口", "周杰伦", "ogg", False, None,
    ),
    "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3": (
        "叶惠美 - 周杰伦", "叶惠美 - 周杰伦", "晴天", "周杰伦", "mp3", True,
        "叶惠美 - 周杰伦/03 晴天 - 周杰伦.lrc",
    ),
    "叶惠美 - 周杰伦/04 以父之名 - 周杰伦.flac": (
        "叶惠美 - 周杰伦", "叶惠美 - 周杰伦", "以父之名", "周杰伦", "flac", False, None,
    ),
    "纯音乐/前奏 - 变奏 - 歌手.aac": (
        "纯音乐", "纯音乐", "前奏 - 变奏", "歌手", "aac", False, None,
    ),
    "纯音乐/纯音乐.wav": ("纯音乐", "纯音乐", "纯音乐", "", "wav", False, None),
}

LYRIC_QINGTIAN = (
    "[00:00.00]从前从前有个人爱你很久\n"
    "[00:05.50]但偏偏风渐渐把距离吹得好远\n"
)
LYRIC_QILIXIANG = "[00:00.00]窗外的麻雀 在电线杆上多嘴\n"
LYRIC_ALPHA = "[00:00.00]alpha line\n"
DECOY_LYRIC = "[00:00.00]DECOY 不应被读取\n"
OUTSIDE_LYRIC = "[00:00.00]OUTSIDE SECRET LYRIC\n"


def _blob_for(rel: str, size: int) -> bytes:
    """Deterministic, non-trivial bytes unique per relative path."""
    seed = (sum(rel.encode("utf-8")) % 251) + 1
    return bytes(((i * 37 + seed) % 256) for i in range(size))


class PlayerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_load_config = server.load_config
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_player_api_"))
        cls.out_dir = cls.tmp_root / "music"
        cls.outside_dir = cls.tmp_root / "outside"
        cls.out_dir.mkdir(parents=True, exist_ok=True)
        cls.outside_dir.mkdir(parents=True, exist_ok=True)
        cls.files: dict[str, bytes] = {}
        cls.lyrics: dict[str, bytes] = {}
        cls.created_files: list[Path] = []
        cls.links: list[tuple[Path, str]] = []
        cls.escape_file: Path | None = None
        cls.escape_dir: Path | None = None
        cls.link_error = ""
        cls.httpd = None
        cls.thread = None
        try:
            cls._build_fixture()
            cls._build_escape_links()
            cls.cfg = {"out_dir": str(cls.out_dir), "port": 0}
            server.load_config = lambda: dict(cls.cfg)
            cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
            cls.port = cls.httpd.server_address[1]
            cls.thread = threading.Thread(
                target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
            )
            cls.thread.start()
        except Exception:
            server.load_config = cls._orig_load_config
            cls._cleanup()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        server.load_config = cls._orig_load_config
        cls._cleanup()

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
        # Remove links explicitly before rmtree: on Windows a junction must be
        # unlinked (not traversed) so the outside target is never touched.
        for link, kind in reversed(getattr(cls, "links", [])):
            try:
                if kind == "file":
                    os.unlink(link)
                else:
                    os.rmdir(link)
            except OSError:
                pass
        cls.links = []
        tmp = getattr(cls, "tmp_root", None)
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)

    # -- fixture helpers --------------------------------------------------
    @classmethod
    def _write(cls, rel: str, data: bytes) -> Path:
        full = cls.out_dir.joinpath(*rel.split("/"))
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
        cls.created_files.append(full)
        return full

    @classmethod
    def _add_track(cls, rel: str, size: int, lyric: str | None = None, bom: bool = False) -> None:
        data = _blob_for(rel, size)
        full = cls._write(rel, data)
        cls.files[rel] = data
        if lyric is not None:
            raw = lyric.encode("utf-8")
            lrc_full = full.parent / (full.stem + ".lrc")
            lrc_full.write_bytes((codecs.BOM_UTF8 + raw) if bom else raw)
            cls.created_files.append(lrc_full)
            cls.lyrics[rel] = raw

    @classmethod
    def _build_fixture(cls) -> None:
        # Root tracks: no " - " -> title=stem, artist="", album=本地曲库.
        cls._add_track("alpha.mp3", 1024, LYRIC_ALPHA, bom=True)
        cls._add_track("Zebra.mp3", 768)
        # Album folders with numbered tracks and lyrics.
        cls._add_track("叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3", 4096, LYRIC_QINGTIAN, bom=True)
        cls._add_track("叶惠美 - 周杰伦/04 以父之名 - 周杰伦.flac", 8192)
        cls._add_track("七里香 - 周杰伦/01 七里香 - 周杰伦.m4a", 3072, LYRIC_QILIXIANG, bom=False)
        cls._add_track("七里香 - 周杰伦/02 借口 - 周杰伦.ogg", 2048)
        # Last " - " split; aac / wav content types.
        cls._add_track("纯音乐/纯音乐.wav", 512)
        cls._add_track("纯音乐/前奏 - 变奏 - 歌手.aac", 1024)
        # Deeply nested folder.
        cls._add_track("Deep/Nested/深藏 - 歌手.mp3", 600)

        # Non-audio, zero-byte, .part and hidden non-audio entries: ignored.
        cls._write("叶惠美 - 周杰伦/notes.txt", b"not audio\n")
        cls._write("叶惠美 - 周杰伦/cover.jpg", b"\xff\xd8\xff\xe0jpeg")
        cls._write("空文件/空文件.mp3", b"")
        cls._write("空文件/下载中.mp3.part", b"partial download data")
        cls._write("空文件/歌词.lrc", b"[00:00.00]not an audio file\n")
        cls._write("空文件/.hidden.txt", b"hidden\n")
        cls._write("空文件/README", b"readme\n")
        cls._write("空文件/封面.jpg", b"\xff\xd8\xff\xe0jpeg")
        # A decoy lyric in another folder must never satisfy 04 以父之名.
        cls._write("纯音乐/04 以父之名 - 周杰伦.lrc", DECOY_LYRIC.encode("utf-8"))
        # Directories: a directory whose name looks like audio, and a plain dir.
        (cls.out_dir / "dirs" / "fake.mp3").mkdir(parents=True, exist_ok=True)
        (cls.out_dir / "dirs" / "plain").mkdir(parents=True, exist_ok=True)
        cls._write("dirs/fake.mp3/inside.txt", b"not audio inside dir\n")
        # Outside-of-root files used by the escape-link tests.
        (cls.outside_dir / "secret.mp3").write_bytes(_blob_for("outside/secret.mp3", 777))
        (cls.outside_dir / "secret.lrc").write_bytes(OUTSIDE_LYRIC.encode("utf-8"))

    @classmethod
    def _try_dir_link(cls, link: Path, target: Path) -> tuple[bool, str]:
        """Create a directory symlink, falling back to a Windows junction.

        Windows symlink creation usually needs Developer Mode / admin rights.
        Junctions need no privilege and exercise the same realpath containment
        check for directory escapes/loops, so they make these tests runnable
        on a normal Windows account.
        """
        try:
            os.symlink(str(target), str(link), target_is_directory=True)
            cls.links.append((link, "dir"))
            return True, "symlink"
        except OSError as e:
            err = f"{type(e).__name__}: {e}"
        if os.name == "nt":
            try:
                proc = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                    capture_output=True, timeout=15,
                )
                if proc.returncode == 0 and link.is_dir():
                    cls.links.append((link, "dir"))
                    return True, "junction"
                err += f"; mklink exit {proc.returncode}"
            except OSError as je:
                err += f"; junction {type(je).__name__}: {je}"
        return False, err

    @classmethod
    def _build_escape_links(cls) -> None:
        """Create symlink/junction escapes to a directory outside out_dir."""
        errors: list[str] = []
        try:
            link = cls.out_dir / "escape_file.mp3"
            os.symlink(str(cls.outside_dir / "secret.mp3"), str(link))
            cls.escape_file = link
            cls.links.append((link, "file"))
        except OSError as e:
            errors.append(f"file symlink: {type(e).__name__}: {e}")

        dlink = cls.out_dir / "escape_dir"
        ok, how = cls._try_dir_link(dlink, cls.outside_dir)
        if ok:
            cls.escape_dir = dlink
        else:
            errors.append(f"dir link: {how}")
        cls.link_error = "; ".join(errors)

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
        """Send a raw HTTP/1.1 request with Connection: close.

        Returns (status, lower-cased headers, body_bytes).  Unlike
        http.client, this also exposes bytes erroneously sent after a HEAD
        response, so "HEAD has no body" can be verified for real.
        """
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

    def assert_error(self, status, hdrs, body, expected_status, *, check_no_abs: bool = True):
        self.assertEqual(status, expected_status, body[:400])
        self.assertIn("application/json", hdrs.get("content-type", "").lower())
        data = json.loads(body.decode("utf-8"))
        self.assertIs(data.get("ok"), False)
        self.assertIsInstance(data.get("error"), str)
        self.assertTrue(data["error"].strip())
        text = body.decode("utf-8")
        # Server-side absolute paths must never leak through error text.
        self.assertNotIn(str(self.out_dir).lower(), text.lower())
        self.assertNotIn(str(self.outside_dir).lower(), text.lower())
        if check_no_abs:
            self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", text), text)
        return data

    @staticmethod
    def _ctype_base(hdrs) -> str:
        return hdrs.get("content-type", "").split(";")[0].strip().lower()

    @staticmethod
    def _media_path(endpoint: str, rel: str) -> str:
        return endpoint + "?path=" + urllib.parse.quote(rel, safe="")

    # -- tests: ping / guide ---------------------------------------------
    def test_ping_reports_version(self):
        status, hdrs, body = self.get("/api/ping")
        self.assertEqual(status, 200, body[:300])
        self.assertIn("application/json", hdrs.get("content-type", "").lower())
        data = json.loads(body.decode("utf-8"))
        self.assertIs(data.get("ok"), True)
        self.assertEqual(data.get("app"), "infinity-music-downloader")
        self.assertRegex(data.get("version", ""), r"^1\.0\.0(-(beta|rc)\.\d+)?$")

    def test_agent_guide_lists_player_surface(self):
        status, _hdrs, body = self.get("/api/agent/guide")
        self.assertEqual(status, 200, body[:300])
        guide = json.loads(body.decode("utf-8"))["guide"]
        self.assertEqual(guide.get("app"), "infinity-music-downloader")
        self.assertRegex(guide.get("version", ""), r"^1\.0\.0(-(beta|rc)\.\d+)?$")
        player = guide.get("player")
        self.assertIsInstance(player, dict)
        for key in ("library", "audio", "lyric", "formats", "range", "note",
                    "stream", "online_lyric", "online_qualities"):
            self.assertIn(key, player)
        self.assertIn("/api/stream", str(player["stream"]))
        self.assertIn("/api/lyric?rid=", str(player["online_lyric"]))
        self.assertEqual(set(player["online_qualities"]), {"mp3_128", "mp3_320", "flac"})
        paths = " ".join(str(e.get("path", "")) for e in guide.get("endpoints", []))
        for endpoint in ("/api/library", "/api/audio", "/api/lyric",
                         "/api/stream", "/api/lyric?rid="):
            self.assertIn(endpoint, paths)
        caps = " ".join(str(c) for c in guide.get("capabilities", []))
        self.assertIn("在线试听", caps)
        self.assertIn("本地播放", caps)
        # 1.0.0-beta.2 adds 8 playlist MCP tools (10 -> 18).
        self.assertEqual(len(guide.get("mcp_tools", [])), 18)

    def test_vendor_static_assets_served_locally(self):
        vendor = ROOT / "desktop" / "web" / "vendor"
        lrc_dir = vendor / "lrc-file-parser"
        lrc_js = lrc_dir / "lrc-file-parser.min.js"
        lrc_license = lrc_dir / "LICENSE"
        notices = vendor / "THIRD_PARTY_NOTICES.md"
        self.assertTrue(lrc_js.is_file(), lrc_js)
        self.assertTrue(lrc_license.is_file(), lrc_license)
        self.assertTrue(notices.is_file(), notices)
        # Contract pins the vendored lrc-file-parser v2.5.0 file sizes.
        self.assertEqual(lrc_js.stat().st_size, 9424)
        self.assertEqual(lrc_license.stat().st_size, 1064)
        cases = [
            ("/vendor/lrc-file-parser/lrc-file-parser.min.js", "application/javascript", lrc_js),
            ("/vendor/lrc-file-parser/LICENSE", "text/plain", lrc_license),
            ("/vendor/THIRD_PARTY_NOTICES.md", "text/plain", notices),
        ]
        for url, ctype, disk in cases:
            with self.subTest(url=url):
                status, hdrs, body = self.get(url)
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(self._ctype_base(hdrs), ctype)
                self.assertEqual(body, disk.read_bytes())
                self.assertEqual(hdrs.get("content-length"), str(len(body)))
        status, hdrs, body = self.raw_request("HEAD", "/vendor/lrc-file-parser/lrc-file-parser.min.js")
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("content-length"), str(lrc_js.stat().st_size))
        self.assertEqual(body, b"")
        # APlayer is removed: its vendor directory and old URLs are gone.
        self.assertFalse((vendor / "aplayer").exists(), "desktop/web/vendor/aplayer must be deleted")
        for old_url in ("/vendor/aplayer/APlayer.min.js", "/vendor/aplayer/APlayer.min.css",
                        "/vendor/aplayer/LICENSE"):
            with self.subTest(old_url=old_url):
                status, hdrs, body = self.get(old_url)
                self.assertEqual(status, 404, body[:200])
                self.assertIn("application/json", hdrs.get("content-type", "").lower())

    def test_vendor_uses_lrc_parser_without_aplayer(self):
        vendor = ROOT / "desktop" / "web" / "vendor"
        self.assertFalse((vendor / "aplayer").exists(), "desktop/web/vendor/aplayer must be deleted")
        for path in vendor.rglob("*"):
            self.assertNotIn("aplayer", path.name.lower(), path)
            self.assertNotIn("aplayer", str(path.relative_to(vendor)).lower(), path)
        notices = (vendor / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("lrc-file-parser", notices)
        self.assertIn("2.5.0", notices)
        self.assertIn("MIT", notices)
        self.assertIn("github.com/lyswhut/lrc-file-parser", notices)
        self.assertNotIn("aplayer", notices.lower())
        js_path = vendor / "lrc-file-parser" / "lrc-file-parser.min.js"
        js_head = js_path.read_text(encoding="utf-8")[:800]
        self.assertIn("lrc-file-parser", js_head.lower(), "upstream license header missing")
        self.assertTrue("license" in js_head.lower() or "mit" in js_head.lower(),
                        "upstream license header missing")
        html = (ROOT / "desktop" / "web" / "index.html").read_text(encoding="utf-8")
        aplayer_hits = html.lower().count("aplayer")
        self.assertEqual(aplayer_hits, 0,
                         f"APlayer references remain in index.html: {aplayer_hits}")
        self.assertTrue("vendor/lrc-file-parser/lrc-file-parser.min.js" in html,
                        "index.html does not load the vendored lrc-file-parser")

    def test_vendor_static_rejects_traversal_and_unknown_types(self):
        for path in (
            "/vendor/../server.py",
            "/vendor/lrc-file-parser/../../server.py",
            "/vendor/%2e%2e/server.py",
            "/vendor/%2e%2e%2fserver.py",
            "/vendor/unknown.exe",
            "/vendor/lrc-file-parser/not-there.js",
        ):
            with self.subTest(path=path):
                status, hdrs, body = self.get(path)
                self.assertIn(status, (400, 404), body[:200])
                self.assertIn("application/json", hdrs.get("content-type", "").lower())
                data = json.loads(body.decode("utf-8"))
                self.assertIs(data.get("ok"), False)
                self.assertNotIn("infinity-music-downloader", body.decode("utf-8", "replace"))

    # -- tests: /api/audio ------------------------------------------------
    def test_audio_full_200_all_formats(self):
        samples = [
            ("alpha.mp3", "audio/mpeg"),
            ("叶惠美 - 周杰伦/04 以父之名 - 周杰伦.flac", "audio/flac"),
            ("七里香 - 周杰伦/01 七里香 - 周杰伦.m4a", "audio/mp4"),
            ("七里香 - 周杰伦/02 借口 - 周杰伦.ogg", "audio/ogg"),
            ("纯音乐/纯音乐.wav", "audio/wav"),
            ("纯音乐/前奏 - 变奏 - 歌手.aac", "audio/aac"),
        ]
        jobs_before = set(getattr(server, "JOBS", {}).keys())
        for rel, expected_ctype in samples:
            with self.subTest(path=rel):
                full = self.out_dir.joinpath(*rel.split("/"))
                before = (full.stat().st_size, full.stat().st_mtime_ns)
                status, hdrs, body = self.get(self._media_path("/api/audio", rel))
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(self._ctype_base(hdrs), expected_ctype)
                self.assertEqual(hdrs.get("accept-ranges"), "bytes")
                self.assertEqual(hdrs.get("content-length"), str(len(self.files[rel])))
                self.assertNotIn("content-range", hdrs)
                self.assertEqual(body, self.files[rel])
                after = (full.stat().st_size, full.stat().st_mtime_ns)
                self.assertEqual(before, after)
        self.assertEqual(set(getattr(server, "JOBS", {}).keys()), jobs_before)

    def test_audio_range_206_exact_slices(self):
        rel = "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"
        data = self.files[rel]
        size = len(data)
        self.assertEqual(size, 4096)
        cases = [
            ("bytes=0-99", 0, 99),
            ("bytes=100-", 100, size - 1),
            ("bytes=-50", size - 50, size - 1),
            ("bytes=0-0", 0, 0),
            ("bytes=4095-4095", 4095, 4095),
        ]
        for range_value, start, end in cases:
            with self.subTest(range=range_value):
                status, hdrs, body = self.get(
                    self._media_path("/api/audio", rel), headers={"Range": range_value}
                )
                self.assertEqual(status, 206, body[:200])
                self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
                self.assertEqual(hdrs.get("accept-ranges"), "bytes")
                self.assertEqual(hdrs.get("content-range"), f"bytes {start}-{end}/{size}")
                self.assertEqual(hdrs.get("content-length"), str(end - start + 1))
                self.assertEqual(body, data[start:end + 1])
        # A non-mp3 format must keep its MIME type on 206 as well.
        rel_flac = "叶惠美 - 周杰伦/04 以父之名 - 周杰伦.flac"
        flac = self.files[rel_flac]
        status, hdrs, body = self.get(
            self._media_path("/api/audio", rel_flac), headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(self._ctype_base(hdrs), "audio/flac")
        self.assertEqual(hdrs.get("content-range"), f"bytes 10-19/{len(flac)}")
        self.assertEqual(hdrs.get("content-length"), "10")
        self.assertEqual(body, flac[10:20])

    def test_audio_invalid_range_returns_416(self):
        rel = "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"
        size = len(self.files[rel])
        cases = [
            "bytes=4096-",        # start == size (out of range)
            "bytes=5000-6000",    # start beyond EOF
            "bytes=100-50",       # reversed
            "bytes=-0",           # zero suffix
            "bytes=0-1,4-5",      # multi-range not supported
            "bytes=0-1, 4-5",
            "bytes=abc",          # malformed
            "bytes=1-2-3",
            "bytes=",
            "items=0-1",          # unsupported unit
        ]
        for range_value in cases:
            with self.subTest(range=range_value):
                status, hdrs, body = self.get(
                    self._media_path("/api/audio", rel), headers={"Range": range_value}
                )
                self.assertEqual(status, 416, body[:200])
                self.assertEqual(hdrs.get("content-range"), f"bytes */{size}")
                self.assertLess(len(body), 1024, "416 must not stream audio bytes")

    def test_audio_head_headers_and_no_body(self):
        rel = "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"
        data = self.files[rel]
        url = self._media_path("/api/audio", rel)
        status, hdrs, body = self.raw_request("HEAD", url)
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-length"), str(len(data)))
        self.assertEqual(body, b"", "HEAD response must not carry a body")
        # HEAD with Range mirrors the 206 headers and still has no body.
        status, hdrs, body = self.raw_request("HEAD", url, headers={"Range": "bytes=0-99"})
        self.assertEqual(status, 206, body[:200])
        self.assertEqual(self._ctype_base(hdrs), "audio/mpeg")
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-range"), f"bytes 0-99/{len(data)}")
        self.assertEqual(hdrs.get("content-length"), "100")
        self.assertEqual(body, b"", "HEAD Range response must not carry a body")

    def test_audio_rejects_unsafe_and_missing_paths(self):
        cases = [
            ("dotdot-windows", r"..\..\Windows\win.ini", 400),
            ("dotdot-slash", "../secret.mp3", 400),
            ("dotdot-inner", "叶惠美 - 周杰伦/../alpha.mp3", 400),
            ("dotdot-inner-backslash", r"叶惠美 - 周杰伦\..\alpha.mp3", 400),
            ("drive-backslash", r"E:\Apps\InfinityMusicDownloader\sample.mp3", 400),
            ("drive-slash", "C:/secret.mp3", 400),
            ("unc-backslash", r"\\server\share\x.mp3", 400),
            ("unc-slash", "//server/share/x.mp3", 400),
            ("root-absolute", "/etc/passwd.mp3", 400),
            ("backslash-absolute", r"\Windows\win.ini", 400),
            ("nul-mid", "alpha.mp3\x00.txt", 400),
            ("nul-end", "alpha.mp3\x00", 400),
            ("non-audio-txt", "叶惠美 - 周杰伦/notes.txt", 400),
            ("non-audio-jpg", "叶惠美 - 周杰伦/cover.jpg", 400),
            ("non-audio-lrc", "alpha.lrc", 400),
            ("non-audio-part", "空文件/下载中.mp3.part", 400),
            ("ads-colon", "alpha.mp3::$DATA", 400),
            ("directory-named-mp3", "dirs/fake.mp3", 404),
            ("missing-root", "missing.mp3", 404),
            ("missing-nested", "叶惠美 - 周杰伦/不存在.mp3", 404),
        ]
        # Note: a trailing-dot alias such as "alpha.mp3." is intentionally not
        # asserted as 400: ntpath.abspath strips trailing dots/spaces, so it
        # aliases alpha.mp3 *inside* out_dir (Windows semantics, no escape).
        for label, rel, expected in cases:
            with self.subTest(case=label):
                status, hdrs, body = self.get(self._media_path("/api/audio", rel))
                self.assert_error(
                    status, hdrs, body, expected, check_no_abs=(expected == 404)
                )
        # Missing / blank path parameter -> 400.
        for url in ("/api/audio", "/api/audio?path=", "/api/audio?path=%20%20",
                    "/api/audio?file=alpha.mp3"):
            with self.subTest(url=url):
                status, hdrs, body = self.get(url)
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)
        # A plain directory is not a playable file: 400 (unsupported extension)
        # or 404 (not a regular file) are both acceptable; never 200/206.
        status, hdrs, body = self.get("/api/audio?path=dirs")
        self.assertIn(status, (400, 404), body[:300])
        self.assert_error(status, hdrs, body, status, check_no_abs=True)
        # Range on a missing file is still 404, not 416.
        status, hdrs, body = self.get(
            self._media_path("/api/audio", "missing.mp3"), headers={"Range": "bytes=0-1"}
        )
        self.assert_error(status, hdrs, body, 404, check_no_abs=True)

    def test_percent_encoded_traversal_and_nul_rejected(self):
        cases = [
            "/api/audio?path=%2e%2e%2fsecret.mp3",
            "/api/audio?path=%2e%2e%5csecret.mp3",
            "/api/audio?path=..%2F..%2FWindows%2Fwin.ini",
            "/api/audio?path=%2e%2e%2f%2e%2e%2fWindows%2fwin.ini",
            "/api/lyric?path=%2e%2e%2fsecret.mp3",
            "/api/lyric?path=..%5C..%5CWindows%5Cwin.ini",
            "/api/audio?path=" + urllib.parse.quote("alpha.mp3\x00.txt", safe=""),
            "/api/lyric?path=" + urllib.parse.quote("alpha.mp3\x00.lrc", safe=""),
        ]
        for url in cases:
            with self.subTest(url=url):
                status, hdrs, body = self.get(url)
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)
                self.assertNotIn(b"OUTSIDE SECRET", body)

    def test_backslash_relative_paths_accepted(self):
        rel_audio = r"叶惠美 - 周杰伦\03 晴天 - 周杰伦.mp3"
        rel_lrc = r"叶惠美 - 周杰伦\03 晴天 - 周杰伦.lrc"
        status, hdrs, body = self.get(self._media_path("/api/audio", rel_audio))
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, self.files["叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"])
        status, hdrs, body = self.get(self._media_path("/api/lyric", rel_lrc))
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, LYRIC_QINGTIAN.encode("utf-8"))

    # -- tests: escape links ----------------------------------------------
    def test_escape_links_rejected(self):
        if self.escape_file is None and self.escape_dir is None:
            self.skipTest("无法创建符号链接或目录联接（%s）" % (self.link_error or "未知原因"))
        audio_paths: list[str] = []
        lyric_paths: list[str] = []
        if self.escape_file is not None:
            audio_paths.append("escape_file.mp3")
            lyric_paths.append("escape_file.mp3")
        if self.escape_dir is not None:
            audio_paths.append("escape_dir/secret.mp3")
            lyric_paths.extend(["escape_dir/secret.mp3", "escape_dir/secret.lrc"])
        for rel in audio_paths:
            with self.subTest(endpoint="audio", path=rel):
                status, hdrs, body = self.get(self._media_path("/api/audio", rel))
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)
                self.assertNotIn(b"OUTSIDE", body)
        for rel in lyric_paths:
            with self.subTest(endpoint="lyric", path=rel):
                status, hdrs, body = self.get(self._media_path("/api/lyric", rel))
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)
                self.assertNotIn(b"OUTSIDE SECRET", body)

    def test_library_excludes_escape_links(self):
        if self.escape_file is None and self.escape_dir is None:
            self.skipTest("无法创建符号链接或目录联接（%s）" % (self.link_error or "未知原因"))
        # Record every directory os.walk actually descends into: a junction
        # pointing outside must be pruned, not merely filtered after walking.
        visited: list[str] = []
        original_walk = os.walk

        def recording_walk(top, *args, **kwargs):
            for item in original_walk(top, *args, **kwargs):
                visited.append(item[0])
                yield item

        os.walk = recording_walk
        try:
            status, _hdrs, body = self.get("/api/library")
        finally:
            os.walk = original_walk
        self.assertEqual(status, 200, body[:300])
        data = json.loads(body.decode("utf-8"))
        paths = [t["path"] for t in data["tracks"]]
        self.assertEqual(paths, EXPECTED_ORDER)
        self.assertNotIn("escape_file.mp3", paths)
        self.assertFalse(any(p.startswith("escape_dir/") for p in paths), paths)
        raw = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("secret.mp3", raw)
        self.assertNotIn("OUTSIDE SECRET", raw)
        self.assertTrue(visited, "os.walk was never called")
        root_real = os.path.normcase(os.path.realpath(self.out_dir))
        escape_abs = os.path.normcase(os.path.abspath(self.out_dir / "escape_dir"))
        outside_abs = os.path.normcase(os.path.abspath(self.outside_dir))
        for dirpath in visited:
            real = os.path.normcase(os.path.realpath(dirpath))
            # Every directory actually visited must really live inside out_dir.
            self.assertEqual(os.path.commonpath([root_real, real]), root_real,
                             f"walked outside out_dir: {dirpath}")
            lexical = os.path.normcase(os.path.abspath(dirpath))
            for forbidden in (escape_abs, outside_abs):
                self.assertFalse(
                    lexical == forbidden or lexical.startswith(forbidden + os.sep),
                    f"junction target was traversed: {dirpath}",
                )
            self.assertNotEqual(os.path.basename(lexical), "escape_dir", dirpath)

    def test_library_handles_junction_loop(self):
        """A junction loop (out_dir\\loop_cycle -> out_dir) must be pruned."""
        loop = self.out_dir / "loop_cycle"
        ok, how = self._try_dir_link(loop, self.out_dir)
        if not ok:
            self.skipTest("无法创建目录符号链接/junction（%s）" % how)
        try:
            started = time.monotonic()
            status, hdrs, body = self.get("/api/library")
            elapsed = time.monotonic() - started
            self.assertEqual(status, 200, body[:300])
            self.assertIn("application/json", hdrs.get("content-type", "").lower())
            self.assertLess(elapsed, 5.0,
                            f"/api/library took {elapsed:.2f}s with a junction loop")
            data = json.loads(body.decode("utf-8"))
            paths = [t["path"] for t in data["tracks"]]
            self.assertEqual(paths, EXPECTED_ORDER)
            self.assertEqual(data.get("count"), len(EXPECTED_ORDER))
            self.assertFalse(any("loop_cycle" in p for p in paths), paths)
            raw = json.dumps(data, ensure_ascii=False)
            self.assertNotIn("loop_cycle", raw)
            self.assertEqual(len(paths), len(set(paths)), "duplicate tracks listed")
        finally:
            try:
                os.rmdir(loop)
            except OSError:
                pass
            self.links[:] = [(p, kind) for p, kind in self.links if p != loop]

    # -- tests: /api/library ----------------------------------------------
    def test_library_lists_recursive_tracks_and_metadata(self):
        status, hdrs, body = self.get("/api/library")
        self.assertEqual(status, 200, body[:300])
        self.assertIn("application/json", hdrs.get("content-type", "").lower())
        data = json.loads(body.decode("utf-8"))
        self.assertIs(data.get("ok"), True)
        tracks = data.get("tracks")
        self.assertIsInstance(tracks, list)
        self.assertEqual(data.get("count"), len(tracks))
        self.assertEqual(len(tracks), len(EXPECTED_ORDER))
        self.assertEqual([t["path"] for t in tracks], EXPECTED_ORDER)

        seen_ids: set[str] = set()
        for track in tracks:
            rel = track["path"]
            with self.subTest(path=rel):
                folder, album, title, artist, ext, has_lyric, lyric_path = EXPECTED_META[rel]
                filename = rel.rsplit("/", 1)[-1]
                full = self.out_dir.joinpath(*rel.split("/"))
                self.assertEqual(track["filename"], filename)
                self.assertEqual(track["folder"], folder)
                self.assertEqual(track["album"], album)
                self.assertEqual(track["title"], title)
                self.assertEqual(track["artist"], artist)
                self.assertEqual(track["ext"], ext)
                self.assertEqual(track["size"], len(self.files[rel]))
                self.assertEqual(track["size"], full.stat().st_size)
                self.assertIsInstance(track["mtime"], (int, float))
                self.assertNotIsInstance(track["mtime"], bool)
                self.assertLessEqual(abs(track["mtime"] - full.stat().st_mtime), 2)
                self.assertIs(track["has_lyric"], has_lyric)
                self.assertEqual(track["lyric_path"], lyric_path)
                # Every path is relative, "/"-separated, with no drive/prefix.
                for value in (rel, track["folder"], track["lyric_path"]):
                    if value is None:
                        continue
                    self.assertNotIn("\\", value)
                    self.assertFalse(value.startswith("/"), value)
                    self.assertIsNone(re.match(r"^[A-Za-z]:", value), value)
                    self.assertNotIn(str(self.out_dir), value)
                self.assertIsInstance(track["id"], str)
                self.assertTrue(track["id"])
                self.assertNotIn("\\", track["id"])
                self.assertNotIn(str(self.out_dir), track["id"])
                self.assertNotIn(track["id"], seen_ids)
                seen_ids.add(track["id"])

        raw = json.dumps(data, ensure_ascii=False)
        self.assertNotIn(str(self.out_dir), raw)
        self.assertNotIn(str(self.out_dir).replace("\\", "/"), raw)
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", raw), "absolute Windows path leaked")
        self.assertNotIn("\\\\", raw, "backslash-separated path leaked")
        for token in (
            "notes.txt", "cover.jpg", "歌词.lrc", "空文件.mp3", ".part",
            ".hidden.txt", "README", "fake.mp3", "inside.txt",
            "04 以父之名 - 周杰伦.lrc",
        ):
            self.assertNotIn(token, raw, f"non-track entry leaked: {token}")

        # Stable ordering on repeated calls.
        status2, _hdrs2, body2 = self.get("/api/library")
        self.assertEqual(status2, 200)
        self.assertEqual(json.loads(body2.decode("utf-8"))["tracks"], tracks)

    def test_library_empty_or_missing_out_dir(self):
        original = self.cfg["out_dir"]
        try:
            empty = self.tmp_root / "empty_out"
            empty.mkdir(exist_ok=True)
            (empty / "readme.txt").write_text("not audio", encoding="utf-8")
            only_zero = self.tmp_root / "only_zero_out"
            only_zero.mkdir(exist_ok=True)
            (only_zero / "zero.mp3").write_bytes(b"")
            (only_zero / "pending.mp3.part").write_bytes(b"partial")
            missing = self.tmp_root / "no_such_out_dir"
            self.assertFalse(missing.exists())
            for label, target in (
                ("empty", empty),
                ("only-zero-and-non-audio", only_zero),
                ("missing", missing),
            ):
                with self.subTest(case=label):
                    self.cfg["out_dir"] = str(target)
                    status, hdrs, body = self.get("/api/library")
                    self.assertEqual(status, 200, body[:300])
                    self.assertIn("application/json", hdrs.get("content-type", "").lower())
                    self.assertEqual(
                        json.loads(body.decode("utf-8")),
                        {"ok": True, "count": 0, "tracks": []},
                    )
        finally:
            self.cfg["out_dir"] = original
        status, _hdrs, body = self.get("/api/library")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["count"], len(EXPECTED_ORDER))

    # -- tests: /api/lyric ------------------------------------------------
    def test_lyric_audio_and_lrc_paths(self):
        samples = [
            ("叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3", "叶惠美 - 周杰伦/03 晴天 - 周杰伦.lrc"),
            ("七里香 - 周杰伦/01 七里香 - 周杰伦.m4a", "七里香 - 周杰伦/01 七里香 - 周杰伦.lrc"),
            ("alpha.mp3", "alpha.lrc"),
        ]
        for audio_rel, lrc_rel in samples:
            expected = self.lyrics[audio_rel]
            for rel in (audio_rel, lrc_rel):
                with self.subTest(path=rel):
                    status, hdrs, body = self.get(self._media_path("/api/lyric", rel))
                    self.assertEqual(status, 200, body[:200])
                    ctype = hdrs.get("content-type", "").lower().replace(" ", "")
                    self.assertEqual(ctype, "text/plain;charset=utf-8")
                    self.assertEqual(hdrs.get("content-length"), str(len(expected)))
                    self.assertEqual(body, expected)
                    self.assertFalse(body.startswith(codecs.BOM_UTF8), "UTF-8 BOM not stripped")
                    self.assertNotIn(codecs.BOM_UTF8, body)
                    self.assertEqual(body.decode("utf-8"), expected.decode("utf-8"))

    def test_lyric_missing_returns_empty_200(self):
        # Existing audio without a same-name .lrc, by audio path and by .lrc path.
        for rel in (
            "叶惠美 - 周杰伦/04 以父之名 - 周杰伦.mp3",
            "叶惠美 - 周杰伦/04 以父之名 - 周杰伦.lrc",
            "七里香 - 周杰伦/02 借口 - 周杰伦.ogg",
            "纯音乐/纯音乐.wav",
        ):
            with self.subTest(path=rel):
                status, hdrs, body = self.get(self._media_path("/api/lyric", rel))
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(body, b"")
                self.assertEqual(hdrs.get("content-length"), "0")
                ctype = hdrs.get("content-type", "").lower().replace(" ", "")
                self.assertEqual(ctype, "text/plain;charset=utf-8")
                self.assertNotIn(b"DECOY", body)
        # The decoy lyric lives in another folder; reading it directly works,
        # but it must never be returned for 叶惠美's track above.
        status, _hdrs, body = self.get(
            self._media_path("/api/lyric", "纯音乐/04 以父之名 - 周杰伦.lrc")
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, DECOY_LYRIC.encode("utf-8"))
        # Valid-extension paths that do not exist have no same-name .lrc:
        # the lyric endpoint's documented exception is 200 + empty body.
        for rel in ("missing.mp3", "missing.lrc", "dirs/fake.mp3"):
            with self.subTest(missing=rel):
                status, hdrs, body = self.get(self._media_path("/api/lyric", rel))
                self.assertEqual(status, 200, body[:200])
                self.assertEqual(body, b"")
                self.assertEqual(hdrs.get("content-length"), "0")

    def test_lyric_rejects_unsafe_and_wrong_extension(self):
        cases = [
            ("dotdot-windows", r"..\..\Windows\win.ini"),
            ("dotdot-slash", "../secret.mp3"),
            ("dotdot-inner", "叶惠美 - 周杰伦/../alpha.mp3"),
            ("dotdot-inner-backslash", r"叶惠美 - 周杰伦\..\alpha.mp3"),
            ("drive-backslash", r"E:\Apps\InfinityMusicDownloader\sample.mp3"),
            ("drive-slash", "C:/secret.lrc"),
            ("unc", r"\\server\share\x.lrc"),
            ("root-absolute", "/etc/passwd"),
            ("backslash-absolute", r"\Windows\win.ini"),
            ("nul-mid", "alpha.mp3\x00.lrc"),
            ("nul-end", "alpha.lrc\x00"),
            ("non-audio-txt", "叶惠美 - 周杰伦/notes.txt"),
            ("non-audio-jpg", "叶惠美 - 周杰伦/cover.jpg"),
            ("non-audio-part", "空文件/下载中.mp3.part"),
            ("ads-colon", "alpha.mp3::$DATA"),
        ]
        for label, rel in cases:
            with self.subTest(case=label):
                status, hdrs, body = self.get(self._media_path("/api/lyric", rel))
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)
                self.assertNotIn(b"OUTSIDE SECRET", body)
        for url in ("/api/lyric", "/api/lyric?path=", "/api/lyric?path=%20%20",
                    "/api/lyric?file=alpha.lrc"):
            with self.subTest(url=url):
                status, hdrs, body = self.get(url)
                self.assert_error(status, hdrs, body, 400, check_no_abs=False)

    # -- tests: read-only guarantee ---------------------------------------
    def test_player_endpoints_are_read_only(self):
        def snapshot():
            result = {}
            for path in self.created_files:
                rel = str(path.relative_to(self.out_dir))
                stat = path.stat()
                result[rel] = (
                    stat.st_size,
                    stat.st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
            outside = {
                str(p.relative_to(self.outside_dir)): (
                    p.stat().st_size, p.stat().st_mtime_ns,
                    hashlib.sha256(p.read_bytes()).hexdigest(),
                )
                for p in self.outside_dir.iterdir()
                if p.is_file()
            }
            return result, outside

        before = snapshot()
        jobs_before = set(getattr(server, "JOBS", {}).keys())
        requests = [
            "/api/library",
            self._media_path("/api/audio", "alpha.mp3"),
            self._media_path("/api/audio", "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"),
            self._media_path("/api/lyric", "alpha.mp3"),
            self._media_path("/api/audio", "missing.mp3"),
            self._media_path("/api/lyric", "../secret.mp3"),
        ]
        for url in requests:
            status, _hdrs, _body = self.get(url)
            self.assertIn(status, (200, 206, 400, 404), url)
        after = snapshot()
        self.assertEqual(before, after, "player endpoints must not modify any file")
        self.assertEqual(set(getattr(server, "JOBS", {}).keys()), jobs_before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
