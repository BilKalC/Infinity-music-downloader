#!/usr/bin/env python3
"""Offline tests for the 1.0.0-beta.2 playlist HTTP API (``/api/playlist*``).

Every test runs against a private ``server.LocalServer`` and points
``server.CONFIG_PATH`` / ``server.PLAYLISTS_PATH`` (and the storage module's
``PLAYLISTS_PATH``) at a temporary directory, so the real
``desktop/playlists.json`` and ``desktop/config.json`` are never touched.
All audio files in the temporary ``out_dir`` are tiny throw-away placeholders.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import server  # noqa: E402
import playlists as playlist_store  # noqa: E402

LIB_FILES = (
    "深夜/01 晴天 - 周杰伦.mp3",
    "深夜/02 以父之名 - 周杰伦.mp3",
    "童话 - 光良.mp3",
)


def mk_item(rid="", path="", name="", artist="", album="", duration=0,
            has_lossless=None, added_at=0, source="search"):
    return {
        "rid": rid, "path": path, "name": name, "artist": artist, "album": album,
        "duration": duration, "has_lossless": has_lossless,
        "added_at": added_at, "source": source,
    }


def mk_playlist(pid, name, items=None, created_at=1, updated_at=1,
                mode="added", direction="asc"):
    return {
        "id": pid, "name": name, "created_at": created_at, "updated_at": updated_at,
        "sort": {"mode": mode, "dir": direction}, "items": list(items or []),
    }


class PlaylistsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_config = server.CONFIG_PATH
        cls._orig_playlists = server.PLAYLISTS_PATH
        cls._orig_store_playlists = playlist_store.PLAYLISTS_PATH

        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_playlists_api_"))
        cls.out_dir = cls.tmp_root / "music"
        cls.cfg_path = cls.tmp_root / "config.json"
        cls.pl_path = cls.tmp_root / "playlists.json"

        server.CONFIG_PATH = cls.cfg_path
        server.PLAYLISTS_PATH = cls.pl_path
        playlist_store.PLAYLISTS_PATH = cls.pl_path

        cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      kwargs={"poll_interval": 0.05}, daemon=True)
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
        server.CONFIG_PATH = cls._orig_config
        server.PLAYLISTS_PATH = cls._orig_playlists
        playlist_store.PLAYLISTS_PATH = cls._orig_store_playlists
        with server.JOBS_LOCK:
            server.JOBS.clear()
        server.ASSISTANT_SESSIONS.clear_all()
        try:
            with server.ASSISTANT_CONFIRMS_LOCK:
                server.ASSISTANT_CONFIRMS.clear()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    # -- fixture helpers ---------------------------------------------------
    def setUp(self) -> None:
        with server.JOBS_LOCK:
            server.JOBS.clear()
        try:
            with server.ASSISTANT_CONFIRMS_LOCK:
                server.ASSISTANT_CONFIRMS.clear()
        except Exception:  # noqa: BLE001
            pass
        self.cfg_path.write_text(json.dumps(
            {"out_dir": str(self.out_dir), "port": 0}, ensure_ascii=False), encoding="utf-8")
        self.pl_path.write_text('{"version": 1, "playlists": []}', encoding="utf-8")
        self._reset_library()

    def _reset_library(self) -> None:
        if self.out_dir.exists():
            shutil.rmtree(self.out_dir)
        (self.out_dir / "深夜").mkdir(parents=True, exist_ok=True)
        for i, rel in enumerate(LIB_FILES):
            (self.out_dir / rel).write_bytes(b"ID3" + bytes([i + 1]) * 64)

    def write_store(self, playlists: list) -> None:
        self.pl_path.write_text(json.dumps(
            {"version": 1, "playlists": playlists}, ensure_ascii=False), encoding="utf-8")

    def read_store(self) -> dict:
        return json.loads(self.pl_path.read_text(encoding="utf-8"))

    # -- HTTP helpers ------------------------------------------------------
    def request(self, method: str, path: str, body=None, timeout: float = 20):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def jreq(self, method: str, path: str, body=None, timeout: float = 20):
        status, raw = self.request(method, path, body, timeout)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            data = None
        return status, data, raw

    def detail_path(self, pid: str) -> str:
        return "/api/playlist?id=" + urllib.parse.quote(pid)

    def create(self, name: str = "深夜") -> dict:
        status, data, raw = self.jreq("POST", "/api/playlists", {"name": name})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        return data["playlist"]

    def detail(self, pid: str) -> dict:
        status, data, raw = self.jreq("GET", self.detail_path(pid))
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        return data["playlist"]

    def add(self, pid: str, items: list):
        return self.jreq("POST", "/api/playlist/add", {"id": pid, "items": items})

    def names(self, pid: str) -> list:
        return [it["name"] for it in self.detail(pid)["items"]]

    def assert_no_abs(self, raw) -> None:
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else (
            raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False))
        self.assertNotIn(str(self.out_dir), text)
        self.assertNotIn(str(self.out_dir).replace("\\", "/"), text)
        self.assertIsNone(re.search(r"[A-Za-z]:[\\/]", text), text[:500])

    # =====================================================================
    # CRUD
    # =====================================================================
    def test_01_crud_create_list_detail_rename_delete(self):
        status, data, raw = self.jreq("POST", "/api/playlists", {"name": "深夜"})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        pl = data["playlist"]
        self.assertRegex(pl["id"], r"^pl_[0-9a-f]{8}$")
        self.assertEqual(pl["name"], "深夜")
        self.assertEqual(pl["count"], 0)
        for key in ("downloaded", "pending", "downloading", "missing"):
            self.assertEqual(pl[key], 0)
        self.assertEqual(pl["sort"], {"mode": "added", "dir": "asc"})
        self.assertIsInstance(pl["created_at"], int)
        self.assertIsInstance(pl["updated_at"], int)

        status, data, raw = self.jreq("GET", "/api/playlists")
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(data["playlists"]), 1)
        s = data["playlists"][0]
        self.assertNotIn("items", s)
        self.assertEqual(set(s.keys()), {
            "id", "name", "count", "downloaded", "pending", "downloading", "missing",
            "created_at", "updated_at", "sort",
        })

        d = self.detail(pl["id"])
        self.assertEqual(d["id"], pl["id"])
        self.assertEqual(d["items"], [])
        self.assertEqual(d["count"], 0)

        time.sleep(1.05)
        status, data, raw = self.jreq("POST", "/api/playlist/rename",
                                       {"id": pl["id"], "name": "晚安"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["playlist"]["name"], "晚安")
        self.assertGreater(data["playlist"]["updated_at"], pl["updated_at"])
        self.assertEqual(self.detail(pl["id"])["name"], "晚安")

        status, data, raw = self.jreq("POST", "/api/playlist/delete", {"id": pl["id"]})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        status, data, raw = self.jreq("GET", self.detail_path(pl["id"]))
        self.assertEqual(status, 404, raw)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"], "播放列表不存在")
        status, data, raw = self.jreq("GET", "/api/playlists")
        self.assertEqual(data["count"], 0)

    def test_02_list_sorted_by_created_at_desc(self):
        self.write_store([
            mk_playlist("pl_00000001", "旧", created_at=100, updated_at=100),
            mk_playlist("pl_00000003", "新", created_at=300, updated_at=300),
            mk_playlist("pl_00000002", "中", created_at=200, updated_at=200),
        ])
        status, data, raw = self.jreq("GET", "/api/playlists")
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["count"], 3)
        self.assertEqual([p["id"] for p in data["playlists"]],
                         ["pl_00000003", "pl_00000002", "pl_00000001"])
        for p in data["playlists"]:
            self.assertNotIn("items", p)

    def test_03_name_validation(self):
        for bad in ("", "   ", "x" * 41, "a\nb", "a\tb", "a\x00b"):
            with self.subTest(name=bad[:20]):
                status, data, raw = self.jreq("POST", "/api/playlists", {"name": bad})
                self.assertEqual(status, 400, raw)
                self.assertFalse(data["ok"])
                self.assertTrue(str(data.get("error") or "").strip())
        # missing / non-string name
        status, data, _ = self.jreq("POST", "/api/playlists", {})
        self.assertEqual(status, 400)
        status, data, _ = self.jreq("POST", "/api/playlists", {"name": 123})
        self.assertEqual(status, 400)

        # 40 chars allowed after strip; stored trimmed
        status, data, raw = self.jreq("POST", "/api/playlists",
                                       {"name": "  " + "字" * 40 + "  "})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["playlist"]["name"], "字" * 40)

        # rename uses the same validation
        pid = data["playlist"]["id"]
        status, bad_data, _ = self.jreq("POST", "/api/playlist/rename",
                                         {"id": pid, "name": "x" * 41})
        self.assertEqual(status, 400)
        status, bad_data, _ = self.jreq("POST", "/api/playlist/rename",
                                         {"id": pid, "name": "ok\nname"})
        self.assertEqual(status, 400)

    def test_04_playlist_limit_50(self):
        for i in range(50):
            self.create(f"列表{i}")
        status, data, raw = self.jreq("POST", "/api/playlists", {"name": "第51个"})
        self.assertEqual(status, 400, raw)
        self.assertIn("播放列表数量已达上限（50）", data["error"])
        status, data, _ = self.jreq("GET", "/api/playlists")
        self.assertEqual(data["count"], 50)

    def test_05_duplicate_names_allowed(self):
        a = self.create("同名")
        b = self.create("同名")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(a["name"], b["name"])
        status, data, _ = self.jreq("GET", "/api/playlists")
        self.assertEqual(data["count"], 2)
        self.assertEqual(self.detail(a["id"])["name"], "同名")
        self.assertEqual(self.detail(b["id"])["name"], "同名")

    def test_06_404_scenarios(self):
        missing = "pl_00000000"
        status, data, _ = self.jreq("GET", self.detail_path(missing))
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "播放列表不存在")
        # missing id parameter also 404
        status, data, _ = self.jreq("GET", "/api/playlist")
        self.assertEqual(status, 404)

        cases = [
            ("POST", "/api/playlist/rename", {"id": missing, "name": "新名"}),
            ("POST", "/api/playlist/delete", {"id": missing}),
            ("POST", "/api/playlist/add", {"id": missing, "items": [{"rid": "1"}]}),
            ("POST", "/api/playlist/remove", {"id": missing, "keys": ["1"]}),
            ("POST", "/api/playlist/clear", {"id": missing}),
            ("POST", "/api/playlist/sort", {"id": missing, "mode": "title"}),
            ("POST", "/api/playlist/reorder", {"id": missing, "keys": []}),
            ("POST", "/api/playlist/download", {"id": missing}),
        ]
        for method, path, body in cases:
            with self.subTest(path=path):
                status, data, raw = self.jreq(method, path, body)
                self.assertEqual(status, 404, raw)
                self.assertFalse(data["ok"])
                self.assertEqual(data["error"], "播放列表不存在")

    # =====================================================================
    # add: dedupe / validation / state
    # =====================================================================
    def test_07_add_rid_dedupe_and_pending_state(self):
        pl = self.create("深夜")
        status, data, raw = self.add(pl["id"], [
            {"rid": "228908", "name": "晴天", "artist": "周杰伦", "album": "叶惠美",
             "duration": 269, "has_lossless": True},
        ])
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 1)
        self.assertEqual(data["skipped"], [])
        self.assertEqual(data["playlist"]["count"], 1)

        # same rid again -> duplicate, nothing added
        status, data, raw = self.add(pl["id"], [{"rid": "228908", "name": "晴天"}])
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 0)
        self.assertEqual(data["skipped"], [{"key": "228908", "reason": "duplicate"}])

        # duplicates inside one batch: first wins, second is skipped
        status, data, raw = self.add(pl["id"], [{"rid": "x1", "name": "甲"},
                                                 {"rid": "x1", "name": "乙"}])
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 1)
        self.assertEqual(len(data["skipped"]), 1)
        self.assertEqual(data["skipped"][0]["key"], "x1")

        d = self.detail(pl["id"])
        self.assertEqual(d["count"], 2)
        it = d["items"][0]
        self.assertEqual(set(it.keys()), {
            "key", "rid", "path", "name", "artist", "album", "duration",
            "has_lossless", "state", "added_at", "source",
        })
        self.assertEqual(it["key"], "228908")
        self.assertEqual(it["rid"], "228908")
        self.assertEqual(it["path"], "")
        self.assertEqual(it["name"], "晴天")
        self.assertEqual(it["artist"], "周杰伦")
        self.assertEqual(it["album"], "叶惠美")
        self.assertEqual(it["duration"], 269)
        self.assertIs(it["has_lossless"], True)
        self.assertEqual(it["state"], "pending")
        self.assertEqual(it["source"], "search")
        self.assertGreater(it["added_at"], 0)

    def test_08_local_path_downloaded_then_missing(self):
        pl = self.create("本地")
        rel = "深夜/01 晴天 - 周杰伦.mp3"
        status, data, raw = self.add(pl["id"], [
            {"path": rel, "name": "晴天", "artist": "周杰伦", "source": "library"},
        ])
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 1)
        it = self.detail(pl["id"])["items"][0]
        self.assertEqual(it["key"], "local:" + rel)
        self.assertEqual(it["rid"], "")
        self.assertEqual(it["path"], rel)
        self.assertEqual(it["state"], "downloaded")
        self.assertEqual(it["source"], "library")

        # same local path again -> duplicate
        status, data, _ = self.add(pl["id"], [{"path": rel}])
        self.assertEqual(data["added"], 0)
        self.assertEqual(data["skipped"][0]["key"], "local:" + rel)
        self.assertEqual(data["skipped"][0]["reason"], "duplicate")

        # delete the actual file -> state flips to missing
        (self.out_dir / rel).unlink()
        d = self.detail(pl["id"])
        self.assertEqual(d["items"][0]["state"], "missing")
        self.assertEqual(d["missing"], 1)
        self.assertEqual(d["downloaded"], 0)

    def test_09_add_invalid_local_path_rejects_whole_batch(self):
        pl = self.create("整批拒绝")
        status, data, raw = self.add(pl["id"], [
            {"rid": "good1", "name": "合法"},
            {"path": "不存在/没有这首歌.mp3", "name": "非法"},
        ])
        self.assertEqual(status, 400, raw)
        self.assertFalse(data["ok"])
        self.assertIn("第 2 条", data["error"])
        self.assertEqual(self.detail(pl["id"])["count"], 0)

        # path safety: absolute / drive letter / traversal -> 400
        for bad in ("C:\\Windows\\x.mp3", "C:/Windows/x.mp3", "/abs/x.mp3",
                    "../x.mp3", "深夜/../../x.mp3"):
            with self.subTest(path=bad):
                status, data, raw = self.add(pl["id"], [{"path": bad}])
                self.assertEqual(status, 400, (bad, raw))
                self.assertEqual(self.detail(pl["id"])["count"], 0)

    def test_10_add_path_backslash_normalized(self):
        pl = self.create("路径")
        status, data, raw = self.add(pl["id"], [
            {"path": "深夜\\01 晴天 - 周杰伦.mp3", "name": "晴天"}])
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 1)
        it = self.detail(pl["id"])["items"][0]
        self.assertEqual(it["path"], "深夜/01 晴天 - 周杰伦.mp3")
        self.assertEqual(it["key"], "local:深夜/01 晴天 - 周杰伦.mp3")
        self.assertEqual(it["state"], "downloaded")

    def test_11_add_argument_validation(self):
        pl = self.create("校验")
        for items in (None, [], "not-a-list", {"rid": "1"}):
            with self.subTest(items=repr(items)[:30]):
                body = {"id": pl["id"]}
                if items is not None:
                    body["items"] = items
                status, data, raw = self.jreq("POST", "/api/playlist/add", body)
                self.assertEqual(status, 400, raw)
                self.assertFalse(data["ok"])
        # neither rid nor path
        status, data, raw = self.add(pl["id"], [{"name": "无凭无据"}])
        self.assertEqual(status, 400, raw)
        self.assertIn("第 1 条", data["error"])
        self.assertIn("rid", data["error"])
        # non-object item
        status, data, raw = self.add(pl["id"], ["bad-item"])
        self.assertEqual(status, 400, raw)

    def test_12_add_over_500_limit(self):
        pl = self.create("上限")
        items = [{"rid": f"r{i:04d}", "name": f"曲{i}"} for i in range(500)]
        status, data, raw = self.add(pl["id"], items)
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 500)
        self.assertEqual(self.detail(pl["id"])["count"], 500)
        # one more -> 400 with the count message
        status, data, raw = self.add(pl["id"], [{"rid": "overflow", "name": "第501"}])
        self.assertEqual(status, 400, raw)
        self.assertIn("播放列表最多 500 首", data["error"])
        self.assertIn("当前 500 首", data["error"])
        self.assertEqual(self.detail(pl["id"])["count"], 500)

    def test_13_add_single_request_over_500(self):
        pl = self.create("单次上限")
        items = [{"rid": f"q{i:04d}"} for i in range(501)]
        status, data, raw = self.add(pl["id"], items)
        self.assertEqual(status, 400, raw)
        self.assertIn("500", data["error"])
        self.assertEqual(self.detail(pl["id"])["count"], 0)

    def test_14_state_downloading_precedence(self):
        pl = self.create("下载中")
        status, data, _ = self.add(pl["id"], [
            {"rid": "D1", "name": "待下1"},
            {"rid": "D2", "name": "待下2"},
            {"rid": "D3", "path": "童话 - 光良.mp3", "name": "童话"},
        ])
        self.assertEqual(status, 200)
        self.assertEqual([it["state"] for it in self.detail(pl["id"])["items"]],
                         ["pending", "pending", "downloaded"])

        job = server.Job({"albumid": "", "name": "占位", "artist": "", "cover": ""},
                         [{"rid": "D1", "name": "待下1"}, {"rid": "D3", "name": "童话"}],
                         kind="songs", out_root=str(self.out_dir))
        job.status = "running"
        with server.JOBS_LOCK:
            server.JOBS[job.id] = job
        states = {it["rid"]: it["state"] for it in self.detail(pl["id"])["items"]}
        # downloading wins over downloaded for D3, others unchanged
        self.assertEqual(states["D1"], "downloading")
        self.assertEqual(states["D2"], "pending")
        self.assertEqual(states["D3"], "downloading")

        # a completed job is not an active task any more
        job.status = "completed"
        states = {it["rid"]: it["state"] for it in self.detail(pl["id"])["items"]}
        self.assertEqual(states["D1"], "pending")
        self.assertEqual(states["D3"], "downloaded")

    # =====================================================================
    # sorting / reorder
    # =====================================================================
    def _sort_fixture(self):
        items = [
            mk_item("r1", name="banana", artist="Zed", added_at=300),
            mk_item("r2", name="Apple", artist="amy", added_at=100),
            mk_item("r3", name="cherry", artist="", added_at=200),
        ]
        self.write_store([mk_playlist("pl_0000abcd", "排序", items=items)])
        return "pl_0000abcd"

    def test_15_sort_title_artist_added_asc_desc(self):
        pid = self._sort_fixture()
        cases = [
            ("title", "asc", ["Apple", "banana", "cherry"]),
            ("title", "desc", ["cherry", "banana", "Apple"]),
            ("artist", "asc", ["cherry", "Apple", "banana"]),
            ("artist", "desc", ["banana", "Apple", "cherry"]),
            ("added", "asc", ["Apple", "cherry", "banana"]),
            ("added", "desc", ["banana", "cherry", "Apple"]),
        ]
        for mode, direction, expected in cases:
            with self.subTest(mode=mode, direction=direction):
                status, data, raw = self.jreq("POST", "/api/playlist/sort",
                                               {"id": pid, "mode": mode, "dir": direction})
                self.assertEqual(status, 200, raw)
                self.assertEqual(data["playlist"]["sort"], {"mode": mode, "dir": direction})
                self.assertEqual(self.names(pid), expected)
                # sorting is persisted to disk immediately
                disk = self.read_store()["playlists"][0]["items"]
                self.assertEqual([it["name"] for it in disk], expected)

    def test_16_sort_manual_and_reorder(self):
        pid = self._sort_fixture()
        before = self.names(pid)
        status, data, raw = self.jreq("POST", "/api/playlist/sort",
                                       {"id": pid, "mode": "manual"})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["playlist"]["sort"], {"mode": "manual", "dir": "asc"})
        self.assertEqual(self.names(pid), before)

        keys = [it["key"] for it in self.detail(pid)["items"]]
        new_keys = [keys[2], keys[0], keys[1]]
        status, data, raw = self.jreq("POST", "/api/playlist/reorder",
                                       {"id": pid, "keys": new_keys})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        d = self.detail(pid)
        self.assertEqual([it["key"] for it in d["items"]], new_keys)
        self.assertEqual(d["sort"], {"mode": "manual", "dir": "asc"})
        self.assertEqual([it["name"] for it in d["items"]],
                         [before[2], before[0], before[1]])

    def test_17_reorder_and_sort_validation(self):
        pid = self._sort_fixture()
        keys = [it["key"] for it in self.detail(pid)["items"]]
        bad_cases = [
            keys[:2],                       # too short
            keys + ["extra"],               # extra key
            [keys[0], keys[0], keys[1]],    # duplicate, missing one
            "not-a-list",
        ]
        for bad in bad_cases:
            with self.subTest(bad=str(bad)[:40]):
                status, data, raw = self.jreq("POST", "/api/playlist/reorder",
                                               {"id": pid, "keys": bad})
                self.assertEqual(status, 400, raw)
                self.assertFalse(data["ok"])
        # order untouched after failed reorder
        self.assertEqual([it["key"] for it in self.detail(pid)["items"]], keys)

        status, data, raw = self.jreq("POST", "/api/playlist/sort",
                                       {"id": pid, "mode": "bogus"})
        self.assertEqual(status, 400, raw)
        status, data, raw = self.jreq("POST", "/api/playlist/sort",
                                       {"id": pid, "mode": "title", "dir": "up"})
        self.assertEqual(status, 400, raw)

    # =====================================================================
    # reconcile / prune
    # =====================================================================
    def _job(self, tracks, out_root=None, name="合集"):
        return server.Job({"albumid": "", "name": name, "artist": "", "cover": ""},
                          tracks, kind="songs", out_root=str(out_root or self.out_dir))

    def test_18_reconcile_done_and_skipped_write_back_path(self):
        pl = self.create("回写")
        status, data, _ = self.add(pl["id"], [
            {"rid": "R_DONE", "name": "晴天"}, {"rid": "R_SKIP", "name": "以父之名"}])
        self.assertEqual(status, 200)
        job = self._job([{"rid": "R_DONE", "name": "晴天"}, {"rid": "R_SKIP", "name": "以父之名"}],
                        name="回写")
        job.status = "completed"
        job.items[0].update(status="done",
                            path=str(self.out_dir / "深夜" / "01 晴天 - 周杰伦.mp3"))
        job.items[1].update(status="skipped",
                            path=str(self.out_dir / "深夜" / "02 以父之名 - 周杰伦.mp3"))
        with server.JOBS_LOCK:
            server.JOBS[job.id] = job

        d = self.detail(pl["id"])
        by_rid = {it["rid"]: it for it in d["items"]}
        self.assertEqual(by_rid["R_DONE"]["path"], "深夜/01 晴天 - 周杰伦.mp3")
        self.assertEqual(by_rid["R_DONE"]["state"], "downloaded")
        self.assertEqual(by_rid["R_SKIP"]["path"], "深夜/02 以父之名 - 周杰伦.mp3")
        self.assertEqual(by_rid["R_SKIP"]["state"], "downloaded")
        self.assertEqual(d["downloaded"], 2)
        # idempotent: a second reconcile finds nothing to change
        self.assertFalse(server._reconcile_playlist_items())

    def test_19_reconcile_ignores_failed_and_cancelled(self):
        pl = self.create("不回写")
        status, data, _ = self.add(pl["id"], [
            {"rid": "R_FAIL", "name": "失败"}, {"rid": "R_CANCEL", "name": "取消"}])
        self.assertEqual(status, 200)
        job = self._job([{"rid": "R_FAIL", "name": "失败"}, {"rid": "R_CANCEL", "name": "取消"}])
        job.status = "completed"
        job.items[0].update(status="failed", path=str(self.out_dir / "深夜" / "03 失败.mp3"))
        job.items[1].update(status="cancelled", path=str(self.out_dir / "深夜" / "04 取消.mp3"))
        with server.JOBS_LOCK:
            server.JOBS[job.id] = job
        d = self.detail(pl["id"])
        for it in d["items"]:
            self.assertEqual(it["path"], "")
            self.assertEqual(it["state"], "pending")
        self.assertEqual(d["pending"], 2)

    def test_20_reconcile_writes_to_all_lists_with_same_rid(self):
        p1 = self.create("甲")
        p2 = self.create("乙")
        self.add(p1["id"], [{"rid": "SAME", "name": "晴天"}])
        self.add(p2["id"], [{"rid": "SAME", "name": "晴天"}])
        job = self._job([{"rid": "SAME", "name": "晴天"}])
        job.status = "completed"
        job.items[0].update(status="done",
                            path=str(self.out_dir / "深夜" / "01 晴天 - 周杰伦.mp3"))
        with server.JOBS_LOCK:
            server.JOBS[job.id] = job
        for pid in (p1["id"], p2["id"]):
            it = self.detail(pid)["items"][0]
            self.assertEqual(it["path"], "深夜/01 晴天 - 周杰伦.mp3")
            self.assertEqual(it["state"], "downloaded")

    def test_21_prune_jobs_reconciles_before_eviction(self):
        pl = self.create("prune")
        self.add(pl["id"], [{"rid": "PRUNE_RID", "name": "晴天"}])
        target = self._job([{"rid": "PRUNE_RID", "name": "晴天"}], name="prune")
        target.status = "completed"
        target.created = 1.0
        target.finished_at = 1.0
        target.items[0].update(status="done",
                               path=str(self.out_dir / "深夜" / "01 晴天 - 周杰伦.mp3"))
        with server.JOBS_LOCK:
            server.JOBS[target.id] = target
        for i in range(12):
            filler = self._job([], name=f"filler{i}")
            filler.status = "completed"
            filler.created = 10.0 + i
            filler.finished_at = 10.0 + i
            with server.JOBS_LOCK:
                server.JOBS[filler.id] = filler
        self.assertEqual(len(server.JOBS), 13)

        server._prune_jobs()  # reconcile happens before the oldest job is dropped

        self.assertNotIn(target.id, server.JOBS)
        self.assertEqual(len(server.JOBS), 12)
        # the path survived even though the producing job is gone
        d = self.detail(pl["id"])
        self.assertEqual(d["items"][0]["path"], "深夜/01 晴天 - 周杰伦.mp3")
        self.assertEqual(d["items"][0]["state"], "downloaded")

    # =====================================================================
    # POST /api/playlist/download
    # =====================================================================
    def _noop_start(self):
        return mock.patch.object(server.Job, "start", lambda self: None)

    def test_22_download_no_pending_400(self):
        pl = self.create("空列表")
        status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 400, raw)
        self.assertEqual(data["error"], "没有待下载的曲目")

        # only a downloaded local item -> still no pending tracks
        self.add(pl["id"], [{"path": "童话 - 光良.mp3", "name": "童话"}])
        status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 400, raw)
        self.assertEqual(data["error"], "没有待下载的曲目")
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 0)

    def test_23_download_creates_exactly_one_songs_job(self):
        pl = self.create("批量下载")
        status, _, _ = self.add(pl["id"], [
            {"rid": "R1", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": True},
            {"rid": "R2", "name": "以父之名", "artist": "周杰伦", "duration": 342},
            {"path": "童话 - 光良.mp3", "name": "童话"},
            {"rid": "DWN", "path": "深夜/01 晴天 - 周杰伦.mp3", "name": "已下载"},
        ])
        self.assertEqual(status, 200)
        with self._noop_start():
            status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["queued"], 2)
        self.assertEqual(data["skipped"], {"downloaded": 2, "downloading": 0, "missing": 0})
        self.assertEqual(data["job"]["kind"], "songs")
        self.assertEqual(data["job"]["title"], "批量下载")
        self.assertEqual(data["job"]["total"], 2)
        self.assertEqual(data["job"]["status"], "queued")

        with server.JOBS_LOCK:
            jobs = list(server.JOBS.values())
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.id, data["job"]["id"])
        self.assertEqual(job.kind, "songs")
        self.assertEqual(job.album["name"], "批量下载")
        self.assertEqual(os.path.basename(job.out_dir), "批量下载")
        self.assertEqual(job.quality, "auto")
        self.assertIs(job.lyric, True)
        self.assertIs(job.overwrite, False)
        self.assertEqual(len(job.items), 2)
        self.assertEqual([it["rid"] for it in job.items], ["R1", "R2"])
        self.assertEqual([it["index"] for it in job.items], [1, 2])
        self.assertIs(job.items[0]["has_lossless"], True)

        # queued job -> those pending rids now read as downloading
        d = self.detail(pl["id"])
        states = {it["key"]: it["state"] for it in d["items"]}
        self.assertEqual(states["R1"], "downloading")
        self.assertEqual(states["R2"], "downloading")
        self.assertEqual(d["downloading"], 2)
        self.assert_no_abs(raw)

    def test_24_download_busy_409(self):
        pl = self.create("忙碌")
        self.add(pl["id"], [{"rid": "B1", "name": "甲"}])
        running = self._job([{"rid": "OTHER", "name": "别的任务"}], name="占位")
        running.status = "running"
        with server.JOBS_LOCK:
            server.JOBS[running.id] = running
        status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 409, raw)
        self.assertFalse(data["ok"])
        self.assertEqual(data.get("code"), "BUSY")
        self.assertIn("已有下载任务进行中", data["error"])
        self.assertIn("请等待完成或先取消", data["error"])
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 1)

    def test_25_download_over_20_tracks_has_no_cap(self):
        pl = self.create("二十二首")
        items = [{"rid": f"N{i:02d}", "name": f"曲{i}"} for i in range(22)]
        status, data, raw = self.add(pl["id"], items)
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["added"], 22)
        with self._noop_start():
            status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["queued"], 22)
        self.assertEqual(data["job"]["total"], 22)
        self.assertEqual(data["job"]["kind"], "songs")
        with server.JOBS_LOCK:
            job = list(server.JOBS.values())[0]
        self.assertEqual(len(job.items), 22)
        self.assertEqual(job.snapshot()["total"], 22)

    def test_26_download_then_cancel_returns_items_to_pending(self):
        pl = self.create("取消")
        self.add(pl["id"], [{"rid": "C1", "name": "甲"}, {"rid": "C2", "name": "乙"}])
        with self._noop_start():
            status, data, _ = self.jreq("POST", "/api/playlist/download", {"id": pl["id"]})
        self.assertEqual(status, 200)
        jid = data["job"]["id"]
        self.assertEqual([it["state"] for it in self.detail(pl["id"])["items"]],
                         ["downloading", "downloading"])
        status, data, raw = self.jreq("POST", "/api/job/cancel", {"id": jid})
        self.assertEqual(status, 200, raw)
        with server.JOBS_LOCK:
            self.assertEqual(server.JOBS[jid].status, "cancelled")
        self.assertEqual([it["state"] for it in self.detail(pl["id"])["items"]],
                         ["pending", "pending"])

    # =====================================================================
    # delete / clear / remove never touch local files
    # =====================================================================
    def test_27_remove_clear_delete_never_delete_audio_files(self):
        pl = self.create("保护文件")
        rel = "童话 - 光良.mp3"
        audio = self.out_dir / rel
        self.assertTrue(audio.is_file())

        # remove
        self.add(pl["id"], [{"path": rel, "name": "童话"}])
        key = "local:" + rel
        status, data, raw = self.jreq("POST", "/api/playlist/remove",
                                       {"id": pl["id"], "keys": [key]})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["removed"], 1)
        self.assertEqual(data["count"], 0)
        self.assertTrue(audio.is_file())

        # clear keeps list, name and sort
        self.add(pl["id"], [{"path": rel, "name": "童话"}])
        self.jreq("POST", "/api/playlist/sort", {"id": pl["id"], "mode": "title"})
        status, data, raw = self.jreq("POST", "/api/playlist/clear", {"id": pl["id"]})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["removed"], 1)
        d = self.detail(pl["id"])
        self.assertEqual(d["name"], "保护文件")
        self.assertEqual(d["count"], 0)
        self.assertEqual(d["sort"], {"mode": "title", "dir": "asc"})
        self.assertTrue(audio.is_file())

        # delete list -> file still there
        self.add(pl["id"], [{"path": rel, "name": "童话"}])
        status, data, raw = self.jreq("POST", "/api/playlist/delete", {"id": pl["id"]})
        self.assertEqual(status, 200, raw)
        self.assertTrue(audio.is_file())
        self.assertEqual(self.jreq("GET", "/api/playlists")[1]["count"], 0)

    def test_28_remove_accepts_rid_and_validates_keys(self):
        pl = self.create("移除")
        self.add(pl["id"], [{"rid": "R1", "name": "甲"}, {"rid": "R2", "name": "乙"},
                            {"rid": "R3", "name": "丙"}])
        status, data, raw = self.jreq("POST", "/api/playlist/remove",
                                       {"id": pl["id"], "keys": ["R1"]})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["removed"], 1)
        self.assertEqual(data["count"], 2)
        # unknown key is simply ignored
        status, data, _ = self.jreq("POST", "/api/playlist/remove",
                                     {"id": pl["id"], "keys": ["nope"]})
        self.assertEqual(status, 200)
        self.assertEqual(data["removed"], 0)
        self.assertEqual(data["count"], 2)
        for bad in (None, [], ["", " "], "R1"):
            with self.subTest(keys=str(bad)[:20]):
                body = {"id": pl["id"]}
                if bad is not None:
                    body["keys"] = bad
                status, data, raw = self.jreq("POST", "/api/playlist/remove", body)
                self.assertEqual(status, 400, raw)

    # =====================================================================
    # corrupt store tolerance
    # =====================================================================
    def test_29_corrupt_playlists_json_is_backed_up_not_500(self):
        for content in ("{not json at all",
                        json.dumps({"version": 1, "playlists": "nope"}),
                        "[]",
                        json.dumps({"version": 1, "playlists": [{"id": 1, "name": "x"}]})):
            with self.subTest(content=content[:30]):
                self.pl_path.write_text(content, encoding="utf-8")
                status, data, raw = self.jreq("GET", "/api/playlists")
                self.assertEqual(status, 200, raw)
                self.assertEqual(data, {"ok": True, "count": 0, "playlists": []})
                self.assertFalse(self.pl_path.exists())
                bad_files = list(self.tmp_root.glob("playlists.json.bad-*"))
                self.assertTrue(bad_files, "corrupt file should be renamed aside")
                for f in bad_files:
                    f.unlink()
        # service keeps working after corruption
        pl = self.create("恢复")
        self.assertEqual(pl["name"], "恢复")
        self.assertEqual(self.jreq("GET", "/api/playlists")[1]["count"], 1)

    # =====================================================================
    # response hygiene / guide
    # =====================================================================
    def test_30_responses_never_leak_absolute_out_dir(self):
        status, data, raw = self.jreq("POST", "/api/playlists", {"name": "洁净"})
        self.assert_no_abs(raw)
        pid = data["playlist"]["id"]
        for body in ({"id": pid, "items": [{"rid": "X1", "name": "晴天"},
                                            {"path": "童话 - 光良.mp3", "name": "童话"}]},):
            status, data, raw = self.jreq("POST", "/api/playlist/add", body)
            self.assertEqual(status, 200, raw)
            self.assert_no_abs(raw)
        for path in ("/api/playlists", self.detail_path(pid)):
            status, data, raw = self.jreq("GET", path)
            self.assertEqual(status, 200, raw)
            self.assert_no_abs(raw)
        # error paths must not echo the temp out_dir either
        for body in ({"id": pid, "items": [{"path": "not-in-library.mp3"}]},):
            status, data, raw = self.jreq("POST", "/api/playlist/add", body)
            self.assertEqual(status, 400, raw)
            self.assert_no_abs(raw)
        with self._noop_start():
            status, data, raw = self.jreq("POST", "/api/playlist/download", {"id": pid})
        self.assertEqual(status, 200, raw)
        self.assert_no_abs(raw)

    def test_31_agent_guide_lists_playlist_surface(self):
        status, data, raw = self.jreq("GET", "/api/agent/guide")
        self.assertEqual(status, 200, raw)
        g = data["guide"]
        self.assertIn("playlists", g)
        self.assertEqual(g["playlists"]["max_playlists"], 50)
        self.assertEqual(g["playlists"]["max_items"], 500)
        self.assertEqual(set(g["playlists"]["states"]),
                         {"downloaded", "downloading", "pending", "missing"})
        self.assertIn("confirm", g["assistant"]["sse_events"])
        names = {t["name"] for t in g["assistant"]["tools"]}
        for name in ("list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
                     "remove_from_playlist", "rename_playlist", "delete_playlist",
                     "download_playlist"):
            self.assertIn(name, names)
        paths = " ".join(str(e.get("path", "")) for e in g["endpoints"])
        for expected in ("/api/playlists", "/api/playlist?id=", "/api/playlist/download",
                         "/api/assistant/confirm"):
            self.assertIn(expected, paths)
        self.assertEqual(len(g["mcp_tools"]), 18)


if __name__ == "__main__":
    unittest.main(verbosity=2)
