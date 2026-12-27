#!/usr/bin/env python3
"""Smoke tests for the 1.0.0-beta.2 playlist MCP tools (10 -> 18) and CLI.

* MCP: ``initialize`` -> ``tools/list`` must expose exactly 18 tools including
  the 8 new playlist names; ``tools/call`` round-trips a few playlist tools
  against the private test server; a real ``mcp_server.py`` stdio subprocess
  is exercised for initialize/tools/list.
* CLI: ``kwdl.py playlist-*`` paths are driven in-process against the same
  private ``server.LocalServer`` (agent_client.CONFIG_PATH is redirected to a
  temp config whose ``port`` is the test server).

All server state paths (CONFIG_PATH / PLAYLISTS_PATH) point at a temp
directory; the real desktop data is never touched.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import agent_client  # noqa: E402
import server  # noqa: E402
import playlists as playlist_store  # noqa: E402
import kwdl  # noqa: E402
import mcp_server  # noqa: E402

OLD_TOOLS = [
    "search_album", "get_album", "download_album", "search_song", "download_song",
    "search_lyric", "get_job_status", "cancel_job", "get_config", "set_out_dir",
]
NEW_TOOLS = [
    "list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
    "remove_from_playlist", "rename_playlist", "delete_playlist", "download_playlist",
]


class PlaylistsCliMcpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_config = server.CONFIG_PATH
        cls._orig_playlists = server.PLAYLISTS_PATH
        cls._orig_store_playlists = playlist_store.PLAYLISTS_PATH
        cls._orig_client_config = agent_client.CONFIG_PATH

        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_playlists_cli_mcp_"))
        cls.out_dir = cls.tmp_root / "music"
        cls.out_dir.mkdir(parents=True, exist_ok=True)
        (cls.out_dir / "童话 - 光良.mp3").write_bytes(b"ID3" + b"\x00" * 32)
        cls.cfg_path = cls.tmp_root / "config.json"
        cls.pl_path = cls.tmp_root / "playlists.json"
        cls.client_cfg_path = cls.tmp_root / "client_config.json"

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

        # kwdl / mcp_server talk to the local service via agent_client.ensure_server:
        # its CONFIG_PATH only needs a port that answers /api/ping with our APP_ID.
        cls.client_cfg_path.write_text(json.dumps({"port": cls.port, "out_dir": str(cls.out_dir)}),
                                       encoding="utf-8")
        agent_client.CONFIG_PATH = cls.client_cfg_path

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
        agent_client.CONFIG_PATH = cls._orig_client_config
        with server.JOBS_LOCK:
            server.JOBS.clear()
        server.ASSISTANT_SESSIONS.clear_all()
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def setUp(self) -> None:
        with server.JOBS_LOCK:
            server.JOBS.clear()
        with server.ASSISTANT_CONFIRMS_LOCK:
            server.ASSISTANT_CONFIRMS.clear()
        server.ASSISTANT_SESSIONS.clear_all()
        self.cfg_path.write_text(json.dumps(
            {"out_dir": str(self.out_dir), "port": 0}, ensure_ascii=False), encoding="utf-8")
        self.pl_path.write_text('{"version": 1, "playlists": []}', encoding="utf-8")
        self.client_cfg_path.write_text(json.dumps(
            {"port": self.port, "out_dir": str(self.out_dir)}), encoding="utf-8")

    # -- helpers -----------------------------------------------------------
    def run_cli(self, *argv):
        """Call kwdl.main(argv) in-process and capture its stdout/stderr."""
        buf = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = kwdl.main([str(a) for a in argv])
        return rc, buf.getvalue(), err.getvalue()

    def run_cli_json(self, *argv):
        rc, out, err = self.run_cli(*argv)
        self.assertEqual(rc, 0, (out, err))
        try:
            return json.loads(out)
        except Exception:  # noqa: BLE001
            self.fail("CLI did not print JSON: rc=%r out=%r err=%r" % (rc, out[:400], err[:400]))

    def mcp_call(self, name, arguments=None):
        res = mcp_server.handle_request("tools/call", {"name": name, "arguments": arguments or {}})
        text = res["content"][0]["text"]
        try:
            payload = json.loads(text)
        except Exception:  # noqa: BLE001
            payload = None
        return res, payload

    def jreq(self, method, path, body=None):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def playlist_count(self) -> int:
        return self.jreq("GET", "/api/playlists")[1]["count"]

    # =====================================================================
    # MCP: initialize -> tools/list
    # =====================================================================
    def test_01_mcp_initialize_and_tools_list_18(self):
        init = mcp_server.handle_request("initialize", {"protocolVersion": "2024-11-05"})
        self.assertEqual(init["serverInfo"]["name"], "infinity-music-downloader")
        self.assertRegex(init["serverInfo"]["version"], r"^1\.0\.0(-(beta|rc)\.\d+)?$")
        self.assertIn("tools", init["capabilities"])

        res = mcp_server.handle_request("tools/list", {})
        tools = res["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(len(names), 18)
        self.assertEqual(len(set(names)), 18)
        self.assertEqual(set(names), set(OLD_TOOLS) | set(NEW_TOOLS))
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(str(t.get("description") or "").strip())

        by_name = {t["name"]: t for t in tools}
        for name in NEW_TOOLS:
            self.assertIn(name, by_name)
        # delete_playlist description must remind the caller to confirm with the user
        self.assertIn("确认", by_name["delete_playlist"]["description"])
        # list_playlists takes no required args; get_playlist accepts id or name
        self.assertEqual(by_name["list_playlists"]["inputSchema"].get("properties"), {})
        self.assertIn("id", by_name["get_playlist"]["inputSchema"]["properties"])
        self.assertIn("name", by_name["get_playlist"]["inputSchema"]["properties"])
        self.assertEqual(len(mcp_server.TOOLS), 18)

    def test_02_mcp_stdio_subprocess_initialize_and_tools_list(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05"}}, ensure_ascii=False),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                        "params": {}}, ensure_ascii=False),
        ]
        cp = subprocess.run(
            [sys.executable, str(DESKTOP / "mcp_server.py")],
            input="\n".join(lines) + "\n", capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60, cwd=str(DESKTOP),
        )
        self.assertEqual(cp.returncode, 0, cp.stderr[-500:])
        replies = {}
        for line in cp.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "id" in obj:
                replies[obj["id"]] = obj
        self.assertIn(1, replies)
        self.assertIn(2, replies)
        self.assertEqual(replies[1]["result"]["serverInfo"]["name"], "infinity-music-downloader")
        names = [t["name"] for t in replies[2]["result"]["tools"]]
        self.assertEqual(len(names), 18)
        for name in NEW_TOOLS:
            self.assertIn(name, names)

    # =====================================================================
    # MCP: tools/call playlist round-trip (via the private HTTP server)
    # =====================================================================
    def test_03_mcp_playlist_tools_call_roundtrip(self):
        res, payload = self.mcp_call("create_playlist", {"name": "MCP 歌单"})
        self.assertFalse(res.get("isError"), res)
        self.assertTrue(payload["ok"])
        pid = payload["id"]
        self.assertRegex(pid, r"^pl_[0-9a-f]{8}$")

        res, payload = self.mcp_call("list_playlists", {})
        self.assertFalse(res.get("isError"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["playlists"][0]["id"], pid)

        res, payload = self.mcp_call("add_to_playlist", {
            "playlist_id": pid, "items": [{"rid": "M1", "name": "晴天", "artist": "周杰伦"}]})
        self.assertFalse(res.get("isError"), res)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["added"], 1)

        res, payload = self.mcp_call("get_playlist", {"id": pid})
        self.assertFalse(res.get("isError"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["rid"], "M1")
        self.assertEqual(payload["items"][0]["state"], "pending")

        res, payload = self.mcp_call("rename_playlist", {"id": pid, "name": "MCP 改名"})
        self.assertFalse(res.get("isError"))
        self.assertEqual(payload["playlist"]["name"], "MCP 改名")

        res, payload = self.mcp_call("remove_from_playlist", {"id": pid, "keys": ["M1"]})
        self.assertFalse(res.get("isError"))
        self.assertEqual(payload["removed"], 1)

        res, payload = self.mcp_call("delete_playlist", {"id": pid})
        self.assertFalse(res.get("isError"))
        self.assertIs(payload["ok"], True)
        self.assertEqual(self.playlist_count(), 0)

    def test_04_mcp_playlist_tool_errors_are_iserror(self):
        res, payload = self.mcp_call("get_playlist", {"id": "pl_00000000"})
        self.assertTrue(res.get("isError"))
        self.assertFalse(payload["ok"])
        self.assertIn("播放列表不存在", payload["error"])

        res, payload = self.mcp_call("add_to_playlist", {"playlist_id": "pl_00000000",
                                                          "items": [{"rid": "x"}]})
        self.assertTrue(res.get("isError"))
        self.assertFalse(payload["ok"])

        res, payload = self.mcp_call("get_playlist", {})
        self.assertTrue(res.get("isError"))
        self.assertIn("id 或 name", payload["error"])

        # duplicate names -> ok:false with candidates (never guesses)
        self.mcp_call("create_playlist", {"name": "同名"})
        self.mcp_call("create_playlist", {"name": "同名"})
        res, payload = self.mcp_call("get_playlist", {"name": "同名"})
        self.assertTrue(res.get("isError"))  # structured ok:false -> isError
        self.assertIs(payload["ok"], False)
        self.assertEqual(len(payload["candidates"]), 2)

    def test_05_mcp_download_playlist_creates_songs_job(self):
        res, payload = self.mcp_call("create_playlist", {
            "name": "MCP 批量", "items": [{"rid": "M1", "name": "甲"}, {"rid": "M2", "name": "乙"}]})
        self.assertFalse(res.get("isError"), res)
        pid = payload["id"]
        with mock.patch.object(server.Job, "start", lambda self: None):
            res, payload = self.mcp_call("download_playlist", {"id": pid})
        self.assertFalse(res.get("isError"), res)
        self.assertIs(payload["ok"], True)
        self.assertEqual(payload["kind"], "songs")
        self.assertEqual(payload["total"], 2)
        self.assertTrue(payload.get("job_id"))
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 1)
            self.assertEqual(list(server.JOBS.values())[0].kind, "songs")

    # =====================================================================
    # CLI: playlists / playlist-create / playlist-add / playlist <id> / playlist-delete
    # =====================================================================
    def test_06_cli_playlists_create_add_detail_delete(self):
        data = self.run_cli_json("playlists", "--json")
        self.assertEqual(data, {"ok": True, "count": 0, "playlists": []})

        data = self.run_cli_json("playlist-create", "深夜", "--json")
        self.assertTrue(data["ok"])
        pid = data["playlist"]["id"]
        self.assertRegex(pid, r"^pl_[0-9a-f]{8}$")
        self.assertEqual(data["playlist"]["name"], "深夜")

        data = self.run_cli_json("playlist-add", pid, "228908", "228909", "--json")
        self.assertTrue(data["ok"])
        self.assertEqual(data["added"], 2)
        self.assertEqual(data["playlist"]["count"], 2)

        # --path adds a local-library item (exists in the temp out_dir)
        data = self.run_cli_json("playlist-add", pid, "--path", "童话 - 光良.mp3", "--json")
        self.assertEqual(data["added"], 1)
        self.assertEqual(data["playlist"]["count"], 3)

        data = self.run_cli_json("playlist", pid, "--json")
        pl = data["playlist"]
        self.assertEqual(pl["id"], pid)
        self.assertEqual(pl["name"], "深夜")
        self.assertEqual(pl["count"], 3)
        self.assertEqual([it["state"] for it in pl["items"]],
                         ["pending", "pending", "downloaded"])

        data = self.run_cli_json("playlists", "--json")
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["playlists"][0]["id"], pid)

        data = self.run_cli_json("playlist-delete", pid, "--json")
        self.assertTrue(data["ok"])
        self.assertEqual(self.playlist_count(), 0)
        rc, out, err = self.run_cli("playlist", pid, "--json")
        self.assertEqual(rc, 2)  # ServiceError -> main returns 2
        self.assertIn("播放列表不存在", out)

    def test_07_cli_playlist_subcommands_roundtrip(self):
        data = self.run_cli_json("playlist-create", "全套", "--json")
        pid = data["playlist"]["id"]
        self.run_cli_json("playlist-add", pid, "A1", "A2", "A3", "--json")

        data = self.run_cli_json("playlist-rename", pid, "全套改名", "--json")
        self.assertEqual(data["playlist"]["name"], "全套改名")

        data = self.run_cli_json("playlist-sort", pid, "added", "--desc", "--json")
        self.assertEqual(data["playlist"]["sort"], {"mode": "added", "dir": "desc"})
        detail = self.run_cli_json("playlist", pid, "--json")["playlist"]
        self.assertEqual([it["key"] for it in detail["items"]], ["A3", "A2", "A1"])

        data = self.run_cli_json("playlist-reorder", pid, "A1", "A3", "A2", "--json")
        self.assertTrue(data["ok"])
        detail = self.run_cli_json("playlist", pid, "--json")["playlist"]
        self.assertEqual([it["key"] for it in detail["items"]], ["A1", "A3", "A2"])
        self.assertEqual(detail["sort"]["mode"], "manual")

        data = self.run_cli_json("playlist-remove", pid, "A2", "--json")
        self.assertEqual(data["removed"], 1)
        self.assertEqual(data["count"], 2)

        data = self.run_cli_json("playlist-clear", pid, "--json")
        self.assertEqual(data["removed"], 2)
        detail = self.run_cli_json("playlist", pid, "--json")["playlist"]
        self.assertEqual(detail["count"], 0)
        self.assertEqual(detail["name"], "全套改名")

    def test_08_cli_playlist_download(self):
        data = self.run_cli_json("playlist-create", "下载", "--json")
        pid = data["playlist"]["id"]
        self.run_cli_json("playlist-add", pid, "D1", "D2", "--json")
        with mock.patch.object(server.Job, "start", lambda self: None):
            data = self.run_cli_json("playlist-download", pid, "--json")
        self.assertTrue(data["ok"])
        self.assertEqual(data["job"]["kind"], "songs")
        self.assertEqual(data["job"]["total"], 2)
        self.assertEqual(data["queued"], 2)
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 1)

    def test_09_cli_human_output_smoke(self):
        rc, out, _err = self.run_cli("playlists")
        self.assertEqual(rc, 0)
        self.assertIn("暂无播放列表", out)

        rc, out, _err = self.run_cli("playlist-create", "人读")
        self.assertEqual(rc, 0)
        self.assertIn("已创建播放列表", out)
        # pull the id via --json for the following steps
        pid = self.run_cli_json("playlists", "--json")["playlists"][0]["id"]

        rc, out, _err = self.run_cli("playlist-add", pid, "H1")
        self.assertEqual(rc, 0)
        self.assertIn("已加入 1 首", out)

        rc, out, _err = self.run_cli("playlist", pid)
        self.assertEqual(rc, 0)
        self.assertIn("人读", out)

        rc, out, _err = self.run_cli("playlist-delete", pid)
        self.assertEqual(rc, 0)
        self.assertIn("已删除", out)

    def test_10_cli_parser_knows_all_playlist_subcommands(self):
        parser = kwdl.build_parser()
        sub = None
        for action in parser._actions:  # noqa: SLF001 - argparse exposes only this
            if hasattr(action, "choices") and isinstance(action.choices, dict):
                sub = action.choices
                break
        self.assertIsNotNone(sub)
        for name in ("playlists", "playlist", "playlist-create", "playlist-add",
                     "playlist-remove", "playlist-rename", "playlist-clear",
                     "playlist-delete", "playlist-sort", "playlist-reorder",
                     "playlist-download"):
            self.assertIn(name, sub, "missing CLI subcommand " + name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
