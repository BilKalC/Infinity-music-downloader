#!/usr/bin/env python3
"""Offline tests for the 1.0.0-beta.2 cover endpoint (``/api/cover``).

Cover sources are tested without network:
- sidecar image in the album folder (cover.jpg / <stem>.jpg)
- embedded ID3v2 APIC (mp3) and FLAC PICTURE
- remote fallback: ``kuwo.search_music`` and ``covers.download_cover`` are patched

``server.CONFIG_PATH`` / ``server.PLAYLISTS_PATH`` / ``covers.COVER_CACHE_DIR``
all point at a temporary directory; the real ``desktop/config.json``,
``desktop/playlists.json`` and ``desktop/cover_cache/`` are never touched.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import covers  # noqa: E402
import kuwo  # noqa: E402
import server  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"JFIF-test-cover" + b"\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\n" + b"png-test-cover"


def _synchsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _id3_with_apic(image: bytes, mime: bytes = b"image/jpeg") -> bytes:
    payload = b"\x00" + mime + b"\x00" + b"\x03" + b"\x00" + image  # enc, mime, type, empty desc
    frame = b"APIC" + len(payload).to_bytes(4, "big") + b"\x00\x00" + payload
    return b"ID3\x03\x00\x00" + _synchsafe(len(frame)) + frame


def _flac_with_picture(image: bytes, mime: bytes = b"image/jpeg") -> bytes:
    pic = (b"\x00\x00\x00\x03" + len(mime).to_bytes(4, "big") + mime
           + b"\x00\x00\x00\x00" + b"\x00" * 16 + len(image).to_bytes(4, "big") + image)
    block = bytes([0x80 | 6]) + len(pic).to_bytes(3, "big") + pic
    return b"fLaC" + block


class CoversApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig = {
            "config_path": server.CONFIG_PATH,
            "playlists_path": server.PLAYLISTS_PATH,
            "cache_dir": covers.COVER_CACHE_DIR,
            "search_music": kuwo.search_music,
            "download_cover": covers.download_cover,
        }
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_covers_api_"))
        cls.cfg_path = cls.tmp_root / "config.json"
        cls.out_dir = cls.tmp_root / "music"
        cls.out_dir.mkdir(parents=True, exist_ok=True)
        cls.cfg_path.write_text(json.dumps({"out_dir": str(cls.out_dir), "port": 0}), encoding="utf-8")
        server.CONFIG_PATH = cls.cfg_path
        server.PLAYLISTS_PATH = cls.tmp_root / "playlists.json"
        covers.COVER_CACHE_DIR = cls.tmp_root / "cover_cache"

        cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        except Exception:  # noqa: BLE001
            pass
        cls.thread.join(timeout=5)
        server.CONFIG_PATH = cls._orig["config_path"]
        server.PLAYLISTS_PATH = cls._orig["playlists_path"]
        covers.COVER_CACHE_DIR = cls._orig["cache_dir"]
        kuwo.search_music = cls._orig["search_music"]
        covers.download_cover = cls._orig["download_cover"]
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def setUp(self) -> None:
        # Reset temp out_dir / playlists / cache per test.
        for p in list(self.out_dir.iterdir()):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
        if server.PLAYLISTS_PATH.exists():
            server.PLAYLISTS_PATH.unlink()
        if covers.COVER_CACHE_DIR.exists():
            shutil.rmtree(covers.COVER_CACHE_DIR, ignore_errors=True)
        covers._NEG.clear()
        covers._KEY_LOCKS.clear()
        kuwo.search_music = self._orig["search_music"]
        covers.download_cover = self._orig["download_cover"]
        with server.JOBS_LOCK:
            server.JOBS.clear()

    # -- helpers -----------------------------------------------------------
    def _write(self, rel: str, data: bytes) -> Path:
        p = self.out_dir.joinpath(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def request(self, path: str, method: str = "GET"):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def jreq(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    # -- tests -------------------------------------------------------------
    def test_01_sidecar_cover_served_for_local_audio(self):
        self._write("叶惠美 - 周杰伦/01 晴天 - 周杰伦.mp3", b"fake-mp3-audio-data")
        self._write("叶惠美 - 周杰伦/cover.jpg", JPEG)
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("叶惠美 - 周杰伦/01 晴天 - 周杰伦.mp3", safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/jpeg")
        self.assertEqual(body, JPEG)
        # HEAD: same headers, no body
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("叶惠美 - 周杰伦/01 晴天 - 周杰伦.mp3", safe=""), method="HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(int(hdrs.get("Content-Length") or 0), len(JPEG))
        self.assertEqual(body, b"")

    def test_02_stem_sidecar_png(self):
        self._write("专辑/01 歌 - 歌手.flac", b"fake-flac-audio-data")
        self._write("专辑/01 歌 - 歌手.png", PNG)
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("专辑/01 歌 - 歌手.flac", safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/png")
        self.assertEqual(body, PNG)

    def test_03_embedded_id3_apic_cover(self):
        self._write("ID3专辑/01 内嵌 - 歌手.mp3", _id3_with_apic(JPEG))
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("ID3专辑/01 内嵌 - 歌手.mp3", safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/jpeg")
        self.assertEqual(body, JPEG)

    def test_04_embedded_flac_picture_cover(self):
        self._write("FLAC专辑/01 无损 - 歌手.flac", _flac_with_picture(JPEG))
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("FLAC专辑/01 无损 - 歌手.flac", safe=""))
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/jpeg")
        self.assertEqual(body, JPEG)

    def test_05_remote_fallback_for_local_path_and_cache(self):
        self._write("稻香 - 周杰伦/01 稻香 - 周杰伦.mp3", b"fake-audio")
        calls = {"search": [], "download": 0}

        def fake_search(keyword, page=1, page_size=20):
            calls["search"].append(keyword)
            return [kuwo.Song("440613", "稻香", "周杰伦", "魔杰座", 223, "https://img1.kuwo.cn/star/albumcover/500/x.jpg")]

        def fake_download(url):
            calls["download"] += 1
            self.assertEqual(url, "https://img1.kuwo.cn/star/albumcover/500/x.jpg")
            return JPEG, "image/jpeg"

        kuwo.search_music = fake_search
        covers.download_cover = fake_download
        path = "/api/cover?path=" + urllib.parse.quote("稻香 - 周杰伦/01 稻香 - 周杰伦.mp3", safe="")
        status, hdrs, body = self.request(path)
        self.assertEqual(status, 200)
        self.assertEqual(body, JPEG)
        self.assertEqual(len(calls["search"]), 1)
        self.assertIn("稻香", calls["search"][0])
        self.assertIn("周杰伦", calls["search"][0])
        self.assertEqual(calls["download"], 1)
        # second request: served from cache, no more network calls
        status2, _h, body2 = self.request(path)
        self.assertEqual(status2, 200)
        self.assertEqual(body2, JPEG)
        self.assertEqual(len(calls["search"]), 1)
        self.assertEqual(calls["download"], 1)
        self.assertTrue(any(covers.COVER_CACHE_DIR.glob("*.img")))

    def test_06_rid_cover_uses_playlist_metadata_and_exact_rid(self):
        status, data = self.jreq("POST", "/api/playlists", {"name": "封面测试"})
        self.assertEqual(status, 200)
        pid = data["playlist"]["id"]
        status, data = self.jreq("POST", "/api/playlist/add", {"id": pid, "items": [
            {"rid": "94237", "name": "七里香", "artist": "周杰伦", "album": "七里香"},
        ]})
        self.assertEqual(status, 200, data)
        seen = {}

        def fake_search(keyword, page=1, page_size=20):
            seen["keyword"] = keyword
            return [
                kuwo.Song("111", "七里香", "翻唱歌手", "其他专辑", 200, "https://img1.kuwo.cn/wrong.jpg"),
                kuwo.Song("94237", "七里香", "周杰伦", "七里香", 299, "https://img1.kuwo.cn/right.jpg"),
            ]

        def fake_download(url):
            seen["url"] = url
            return JPEG, "image/jpeg"

        kuwo.search_music = fake_search
        covers.download_cover = fake_download
        status, hdrs, body = self.request("/api/cover?rid=94237")
        self.assertEqual(status, 200, body[:200])
        self.assertEqual(body, JPEG)
        self.assertIn("七里香", seen["keyword"])
        self.assertIn("周杰伦", seen["keyword"])
        self.assertEqual(seen["url"], "https://img1.kuwo.cn/right.jpg")  # exact rid wins

    def test_07_404_when_no_cover_found(self):
        self._write("无封面/01 无名 - 歌手.mp3", b"fake-audio")
        kuwo.search_music = lambda *a, **k: []
        status, hdrs, body = self.request("/api/cover?path=" + urllib.parse.quote("无封面/01 无名 - 歌手.mp3", safe=""))
        self.assertEqual(status, 404)
        self.assertIn("application/json", hdrs.get("Content-Type", "").lower())
        data = json.loads(body.decode("utf-8"))
        self.assertFalse(data["ok"])

    def test_08_validation_and_path_safety(self):
        # no params
        status, _h, _b = self.request("/api/cover")
        self.assertEqual(status, 400)
        # traversal / absolute / non-audio / wrong ext
        for bad in ("../secret.mp3", "..\\secret.mp3", "C:\\Windows\\x.mp3", "/etc/passwd",
                    "叶惠美 - 周杰伦/cover.jpg", "叶惠美 - 周杰伦/notes.txt"):
            status, _h, _b = self.request("/api/cover?path=" + urllib.parse.quote(bad, safe=""))
            self.assertEqual(status, 400, bad)
        # missing audio file (no metadata) -> 404, never 500
        status, _h, _b = self.request("/api/cover?path=" + urllib.parse.quote("不存在/01 x - y.mp3", safe=""))
        self.assertEqual(status, 404)

    def test_09_library_payload_includes_cover_url_and_it_resolves(self):
        self._write("叶惠美 - 周杰伦/01 晴天 - 周杰伦.mp3", b"fake-audio")
        self._write("叶惠美 - 周杰伦/cover.jpg", JPEG)
        status, _h, body = self.request("/api/library")
        self.assertEqual(status, 200)
        tracks = json.loads(body.decode("utf-8"))["tracks"]
        self.assertEqual(len(tracks), 1)
        t = tracks[0]
        self.assertIn("cover", t)
        self.assertTrue(t["cover"].startswith("/api/cover?path="))
        self.assertNotIn("\\", t["cover"])
        self.assertNotIn(str(self.out_dir), t["cover"])
        status, hdrs, img = self.request(t["cover"])
        self.assertEqual(status, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/jpeg")
        self.assertEqual(img, JPEG)

    def test_10_remote_download_restricted_to_kuwo_hosts(self):
        self.assertIsNone(covers.download_cover("http://example.com/cover.jpg"))
        self.assertIsNone(covers.download_cover("file:///C:/Windows/win.ini"))
        self.assertIsNone(covers.download_cover("ftp://img1.kuwo.cn/x.jpg"))
        self.assertIsNone(covers.download_cover(""))
        # non-image bytes from a kuwo URL must be rejected too
        class _Resp:
            def __init__(self, data):
                self._data = data

            def read(self, n=-1):
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        orig = covers.urllib.request.urlopen
        try:
            covers.urllib.request.urlopen = lambda *a, **k: _Resp(b"<html>not an image</html>")
            self.assertIsNone(covers.download_cover("https://img1.kuwo.cn/x.jpg"))
        finally:
            covers.urllib.request.urlopen = orig


if __name__ == "__main__":
    unittest.main(verbosity=2)
