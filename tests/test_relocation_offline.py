#!/usr/bin/env python3
"""Offline regression tests for the Infinity Music Downloader relocation API.

Network calls are replaced with small in-memory fakes; this verifies the local
HTTP surface, job kinds, output naming and backward compatibility without
touching the user's running service or downloading anything.
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import kuwo  # noqa: E402
import server  # noqa: E402


class RelocationApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig = {
            "search_music": kuwo.search_music,
            "search_album": kuwo.search_album,
            "search_lyric": getattr(kuwo, "search_lyric", None),
            "resolve_track_url": kuwo.resolve_track_url,
            "get_lyric": kuwo.get_lyric,
            "download": server.Job._download,
        }

        def fake_search_music(keyword, page=1, page_size=20):
            return [
                kuwo.Song("228908", "晴天", "周杰伦", "叶惠美", 269, "https://img/cover.jpg",
                          [kuwo.Quality("flac", 2000, "flac", "25.0Mb", 26214400),
                           kuwo.Quality("mp3", 320, "mp3", "8.5Mb", 8912896)]),
                kuwo.Song("126543", "童话", "光良", "童话", 246, "",
                          [kuwo.Quality("mp3", 128, "mp3", "3.7Mb", 3880000)]),
            ][:page_size]

        def fake_search_album(keyword, page=1, page_size=12):
            return [kuwo.Album("1293", "叶惠美", "周杰伦", 10, "2003-07-31", "阿尔发音乐", "https://img/a.jpg")]

        def fake_search_lyric(q, limit=10):
            return [{
                "rid": "228908", "name": "晴天", "title": "晴天", "artist": "周杰伦",
                "album": "叶惠美", "duration": 269, "cover": "", "has_lossless": True,
                "lyric_snippet": "…从前从前 有个人爱你很久…",
                "matched_line": "从前从前 有个人爱你很久",
                "score": 97.25, "qualities": [],
            }][:limit]

        def fake_resolve(rid, pref="auto", has_lossless=None, profile_order=None):
            return {"url": "https://fake.local/" + str(rid), "format": "mp3", "bitrate": 128,
                    "profile": "test", "raw": ""}

        def fake_lyric(rid):
            return ("从前从前 有个人爱你很久", "[00:00.00]从前从前 有个人爱你很久")

        def fake_download(self, url, tmp, item):
            with open(tmp, "wb") as f:
                f.write(b"ID3" + b"x" * 1024)
            self._set(item, bytes=1027, total=1027, percent=100.0)
            return True

        kuwo.search_music = fake_search_music
        kuwo.search_album = fake_search_album
        kuwo.search_lyric = fake_search_lyric
        kuwo.resolve_track_url = fake_resolve
        kuwo.get_lyric = fake_lyric
        server.Job._download = fake_download

        cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        server._CURRENT_PORT = cls.port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)
        for name, value in cls._orig.items():
            if name == "download":
                server.Job._download = value
            elif value is not None:
                setattr(kuwo, name, value)

    def request(self, method: str, path: str, body: dict | None = None):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def wait_job(self, job_id: str, timeout: float = 8.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            code, data = self.request("GET", "/api/job?id=" + job_id)
            self.assertEqual(code, 200, data)
            if data["job"]["status"] in ("completed", "cancelled"):
                return data["job"]
            time.sleep(0.05)
        self.fail("job did not finish: " + job_id)

    def test_ping_brand(self):
        code, data = self.request("GET", "/api/ping")
        self.assertEqual(code, 200)
        self.assertEqual(data["app"], "infinity-music-downloader")
        self.assertRegex(data["version"], r"^1\.0\.0(-(beta|rc)\.\d+)?$")

    def test_search_song_fields(self):
        code, data = self.request("GET", "/api/search/song?keyword=" + urllib.parse.quote("晴天"))
        self.assertEqual(code, 200, data)
        self.assertEqual(data["keyword"], "晴天")
        song = data["songs"][0]
        for key in ("rid", "name", "title", "artist", "album", "duration", "cover", "has_lossless", "qualities"):
            self.assertIn(key, song)
        self.assertEqual(song["name"], song["title"])
        self.assertTrue(song["has_lossless"])
        self.assertEqual({q["format"] for q in song["qualities"]}, {"flac", "mp3"})

    def test_search_album_new_and_legacy(self):
        for path in ("/api/search/album?keyword=" + urllib.parse.quote("叶惠美"),
                     "/api/album/search?q=" + urllib.parse.quote("叶惠美")):
            code, data = self.request("GET", path)
            self.assertEqual(code, 200, data)
            self.assertEqual(data["albums"][0]["albumid"], "1293")

    def test_search_lyric_fields_and_empty_input(self):
        code, data = self.request("GET", "/api/search/lyric?q=" + urllib.parse.quote("从前从前有个人爱你很久"))
        self.assertEqual(code, 200, data)
        self.assertEqual(data["count"], 1)
        row = data["songs"][0]
        for key in ("rid", "name", "artist", "album", "lyric_snippet", "matched_line", "score"):
            self.assertIn(key, row)
        self.assertEqual(row["matched_line"], "从前从前 有个人爱你很久")
        self.assertEqual(row["score"], 97.2)
        code, data = self.request("GET", "/api/search/lyric?q=")
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])

    def test_song_job_writes_audio_and_lrc(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, data = self.request("POST", "/api/job", {
                "kind": "song",
                "song": {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": True},
                "quality": "mp3_128", "lyric": True, "out_dir": tmp,
            })
            self.assertEqual(code, 200, data)
            job = data["job"]
            self.assertEqual(job["kind"], "song")
            self.assertEqual(job["title"], "晴天 - 周杰伦")
            self.assertEqual(job["items"][0]["index"], 1)
            done = self.wait_job(job["id"])
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["counts"]["done"], 1)
            item = done["items"][0]
            self.assertTrue(Path(item["path"]).is_file(), item)
            self.assertTrue(Path(item["lyric_path"]).is_file(), item)
            self.assertEqual(Path(item["path"]).parent.name, "晴天 - 周杰伦")
            self.assertEqual(Path(item["path"]).name, "01 晴天 - 周杰伦.mp3")

    def test_songs_job_numbers_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, data = self.request("POST", "/api/job", {
                "kind": "songs",
                "collection": {"name": "周末歌单", "artist": ""},
                "tracks": [
                    {"rid": "126543", "name": "童话", "artist": "光良", "duration": 246},
                    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "no": 99},
                ],
                "quality": "mp3_128", "lyric": False, "out_dir": tmp,
            })
            self.assertEqual(code, 200, data)
            job = data["job"]
            self.assertEqual(job["kind"], "songs")
            self.assertEqual(job["title"], "周末歌单")
            done = self.wait_job(job["id"])
            self.assertEqual(done["status"], "completed")
            self.assertEqual([it["index"] for it in done["items"]], [1, 2])
            self.assertEqual(Path(done["out_dir"]).name, "周末歌单")
            self.assertTrue(Path(done["items"][0]["path"]).name.startswith("01 童话 - 光良."))
            self.assertTrue(Path(done["items"][1]["path"]).name.startswith("02 晴天 - 周杰伦."))
            self.assertFalse(done["items"][0]["lyric_path"])

    def test_album_job_preserves_track_numbers_and_legacy_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = {
                "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦"},
                "tracks": [
                    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "no": 3},
                    {"rid": "126543", "name": "童话", "artist": "光良", "duration": 246, "no": 5},
                ],
                "quality": "mp3_128", "lyric": False, "out_dir": tmp,
            }
            code, data = self.request("POST", "/api/job", body)
            self.assertEqual(code, 200, data)
            job = data["job"]
            self.assertEqual(job["kind"], "album")
            self.assertEqual(job["title"], "叶惠美 - 周杰伦")
            done = self.wait_job(job["id"])
            self.assertEqual(done["status"], "completed")
            self.assertEqual([it["index"] for it in done["items"]], [3, 5])
            self.assertEqual(Path(done["out_dir"]).name, "叶惠美 - 周杰伦")
            self.assertTrue(Path(done["items"][0]["path"]).name.startswith("03 晴天 - 周杰伦."))
            self.assertTrue(Path(done["items"][1]["path"]).name.startswith("05 童话 - 光良."))

    def test_invalid_job_kind_and_missing_rid(self):
        code, data = self.request("POST", "/api/job", {"kind": "video", "tracks": [{"rid": "1"}]})
        self.assertEqual(code, 400)
        code, data = self.request("POST", "/api/job", {"kind": "song", "song": {"name": "x"}})
        self.assertEqual(code, 400)

    def test_agent_guide_lists_new_surface(self):
        code, data = self.request("GET", "/api/agent/guide")
        self.assertEqual(code, 200, data)
        g = data["guide"]
        self.assertEqual(g["app"], "infinity-music-downloader")
        self.assertEqual(g["product"], "Infinity Music Downloader")
        names = {t["name"] for t in g["mcp_tools"]}
        self.assertEqual(names, {"search_album", "get_album", "download_album", "search_song", "download_song",
                                 "get_job_status", "cancel_job", "get_config", "set_out_dir", "search_lyric",
                                 "list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
                                 "remove_from_playlist", "rename_playlist", "delete_playlist", "download_playlist"})
        paths = " ".join(e["path"] for e in g["endpoints"])
        for expected in ("/api/search/song", "/api/search/album", "/api/search/lyric"):
            self.assertIn(expected, paths)
        examples = "\n".join(g["cli_examples"])
        self.assertIn("lyric-search", examples)
        self.assertIn("song-search", examples)
        # out_dir is runtime config (may be migrated separately); code-owned guide text must be clean.
        self.assertNotIn("KuwoAlbumDL", json.dumps({
            "endpoints": g["endpoints"], "cli_examples": g["cli_examples"],
            "job_examples": g["job_examples"],
        }, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
