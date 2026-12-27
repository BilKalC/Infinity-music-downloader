#!/usr/bin/env python3
"""Offline tests for the 1.0.0-beta.2 AI assistant ``confirm`` gate.

A scripted fake OpenAI-compatible upstream (ephemeral ``ThreadingHTTPServer``)
answers ``/v1/chat/completions``.  The tests run their own ``server.LocalServer``
and point ``server.CONFIG_PATH`` / ``server.PLAYLISTS_PATH`` at temp files, so
the real desktop config / playlists and any running service are never touched.

The SSE stream is read line-by-line on an open ``http.client`` response; when a
``confirm`` event shows up the test posts ``/api/assistant/confirm`` on a
separate connection while the chat request thread is blocked at the gate.
"""
from __future__ import annotations

import http.client
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import kuwo  # noqa: E402
import server  # noqa: E402
import playlists as playlist_store  # noqa: E402

FAKE_KEY = "sk-test-confirm-3c9a1d7b"


# ---------------------------------------------------------------------------
# Scripted fake OpenAI-compatible upstream (same shape as test_assistant_api)
# ---------------------------------------------------------------------------

class FakeUpstreamState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.script: list = []          # callables(body) -> (status, headers, chunks)
        self.requests: list[dict] = []  # captured request bodies

    def reset(self) -> None:
        with self.lock:
            self.script = []
            self.requests = []


STATE = FakeUpstreamState()


class FakeUpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _send(self, status: int, headers: dict, body: bytes, *, chunks=None) -> None:
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        if chunks is None:
            self.send_header("Content-Length", str(len(body)))
        else:
            self.send_header("Connection", "close")
        self.end_headers()
        try:
            if chunks is not None:
                for part in chunks:
                    self.wfile.write(part)
                    self.wfile.flush()
                self.close_connection = True
            elif body:
                self.wfile.write(body)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):  # noqa: N802
        self._send(404, {"Content-Type": "application/json"}, b'{"error":{"message":"not found"}}')

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            body = {}
        with STATE.lock:
            STATE.requests.append({
                "method": "POST", "path": self.path,
                "auth": self.headers.get("Authorization", ""), "body": body,
            })
            script = STATE.script
        if not self.path.endswith("/chat/completions"):
            self._send(404, {"Content-Type": "application/json"}, b'{"error":{"message":"not found"}}')
            return
        if not script:
            self._send(500, {"Content-Type": "application/json"}, b'{"error":{"message":"no script"}}')
            return
        step = script.pop(0) if len(script) > 1 else script[0]
        try:
            status, headers, chunks = step(body)
        except Exception as e:  # noqa: BLE001
            self._send(500, {"Content-Type": "application/json"},
                       json.dumps({"error": {"message": str(e)}}).encode("utf-8"))
            return
        self._send(status, headers, b"", chunks=chunks)


def sse_chunks(events: list[str]) -> list[bytes]:
    return [("data: " + e + "\n\n").encode("utf-8") for e in events]


def sse_step(events: list[str], status: int = 200):
    def step(body):
        return status, {"Content-Type": "text/event-stream", "Cache-Control": "no-cache"}, sse_chunks(events)
    return step


def delta_event(content: str, finish: str | None = None) -> str:
    d = {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish}]}
    return json.dumps(d, ensure_ascii=False)


def tool_call_events(call_id: str, name: str, args_json: str) -> list[str]:
    """One tool_call delivered across a few delta chunks, then [DONE]."""
    return [
        json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "id": call_id, "type": "function",
             "function": {"name": name, "arguments": args_json[:3]}}
        ]}}]}),
        json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": args_json[3:]}}
        ]}}]}),
        json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}),
        "[DONE]",
    ]


class AssistantConfirmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig_config = server.CONFIG_PATH
        cls._orig_playlists = server.PLAYLISTS_PATH
        cls._orig_store_playlists = playlist_store.PLAYLISTS_PATH

        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_assistant_confirm_"))
        cls.out_dir = cls.tmp_root / "music"
        cls.out_dir.mkdir(parents=True, exist_ok=True)
        cls.cfg_path = cls.tmp_root / "config.json"
        cls.pl_path = cls.tmp_root / "playlists.json"

        server.CONFIG_PATH = cls.cfg_path
        server.PLAYLISTS_PATH = cls.pl_path
        playlist_store.PLAYLISTS_PATH = cls.pl_path

        cls.up = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstreamHandler)
        cls.up.daemon_threads = True
        cls.up_port = cls.up.server_address[1]
        cls.up_thread = threading.Thread(target=cls.up.serve_forever,
                                         kwargs={"poll_interval": 0.05}, daemon=True)
        cls.up_thread.start()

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
        try:
            cls.up.shutdown()
            cls.up.server_close()
        except Exception:  # noqa: BLE001
            pass
        cls.up_thread.join(timeout=5)
        server.CONFIG_PATH = cls._orig_config
        server.PLAYLISTS_PATH = cls._orig_playlists
        playlist_store.PLAYLISTS_PATH = cls._orig_store_playlists
        server.ASSISTANT_SESSIONS.clear_all()
        with server.JOBS_LOCK:
            server.JOBS.clear()
        with server.ASSISTANT_CONFIRMS_LOCK:
            server.ASSISTANT_CONFIRMS.clear()
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    # -- fixtures ----------------------------------------------------------
    def setUp(self) -> None:
        STATE.reset()
        server.ASSISTANT_SESSIONS.clear_all()
        server._ASSISTANT_KEY = ""
        with server.JOBS_LOCK:
            server.JOBS.clear()
        with server.ASSISTANT_CONFIRMS_LOCK:
            server.ASSISTANT_CONFIRMS.clear()
        self.cfg_path.write_text(json.dumps(
            {"out_dir": str(self.out_dir), "port": 0}, ensure_ascii=False), encoding="utf-8")
        self.pl_path.write_text('{"version": 1, "playlists": []}', encoding="utf-8")

    # -- HTTP helpers ------------------------------------------------------
    def jreq(self, method: str, path: str, body=None, timeout: float = 20):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            payload = None
        return status, payload, raw

    def configure(self) -> None:
        status, data, raw = self.jreq("POST", "/api/assistant/config", {
            "base_url": f"http://127.0.0.1:{self.up_port}/v1",
            "api_key": FAKE_KEY, "model": "test-model",
        })
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["configured"])

    def make_playlist(self, name: str, items: list | None = None) -> str:
        status, data, raw = self.jreq("POST", "/api/playlists", {"name": name})
        self.assertEqual(status, 200, raw)
        pid = data["playlist"]["id"]
        if items:
            status, data, raw = self.jreq("POST", "/api/playlist/add",
                                           {"id": pid, "items": items})
            self.assertEqual(status, 200, raw)
        return pid

    def playlist_count(self) -> int:
        return self.jreq("GET", "/api/playlists")[1]["count"]

    def sse_chat(self, sid: str, message: str, on_confirm=None, timeout: float = 30.0):
        """POST /api/assistant/chat and read the SSE stream incrementally.

        ``on_confirm(event)`` is invoked (synchronously, from the reading thread)
        as soon as a ``confirm`` event arrives — it may post to
        ``/api/assistant/confirm`` or ``/api/assistant/reset``.
        """
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        body = json.dumps({"id": sid, "message": message}, ensure_ascii=False).encode("utf-8")
        conn.request("POST", "/api/assistant/chat", body=body,
                     headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
        resp = conn.getresponse()
        status = resp.status
        headers = {k.lower(): v for k, v in resp.getheaders()}
        events: list[dict] = []
        chunks: list[bytes] = []
        if status != 200:
            raw = resp.read()
            conn.close()
            return status, headers, events, raw.decode("utf-8", "replace")
        while True:
            line = resp.readline()
            if not line:
                break
            chunks.append(line)
            text = line.decode("utf-8", "replace").strip()
            if text.startswith("data:"):
                payload = text[5:].strip()
                if payload:
                    ev = json.loads(payload)
                    events.append(ev)
                    if ev.get("type") == "confirm" and on_confirm is not None:
                        on_confirm(ev)
        conn.close()
        return status, headers, events, b"".join(chunks).decode("utf-8", "replace")

    def assert_seq_strictly_increasing(self, events: list[dict]) -> None:
        seqs = [e["seq"] for e in events]
        self.assertEqual(seqs, list(range(1, len(events) + 1)), seqs)
        for a, b in zip(seqs, seqs[1:]):
            self.assertLess(a, b)

    @staticmethod
    def squash_types(events: list[dict]) -> list[str]:
        """Event types with consecutive ``delta`` frames collapsed (text is streamed per char)."""
        out: list[str] = []
        for e in events:
            t = e["type"]
            if t == "delta" and out and out[-1] == "delta":
                continue
            out.append(t)
        return out

    def assert_no_key(self, *blobs) -> None:
        for b in blobs:
            text = b if isinstance(b, str) else json.dumps(b, ensure_ascii=False)
            self.assertNotIn(FAKE_KEY, text, "API key leaked")

    def _post_prompts(self) -> list:
        return [r for r in STATE.requests if r.get("method") == "POST"]

    # =====================================================================
    # 1) approve -> tool_call appears only after the confirm answer
    # =====================================================================
    def test_01_approve_delete_playlist_event_sequence(self):
        self.configure()
        pid = self.make_playlist("深夜", [
            {"rid": "1", "name": "晴天"}, {"rid": "2", "name": "以父之名"}])
        STATE.script = [
            sse_step(tool_call_events("call_del", "delete_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("已删除《深夜》。", "stop"), "[DONE]"]),
        ]
        captured = {}

        def on_confirm(ev):
            captured["ev"] = dict(ev)
            st, data, raw = self.jreq("POST", "/api/assistant/confirm", {
                "id": "confirm-approve", "confirm_id": ev["confirm_id"], "approve": True})
            captured["status"] = st
            captured["data"] = data

        status, headers, events, text = self.sse_chat(
            "confirm-approve", "删掉《深夜》", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", headers.get("content-type", "").lower())
        self.assertEqual(self.squash_types(events),
                         ["confirm", "tool_call", "tool_result", "delta", "done"])
        self.assert_seq_strictly_increasing(events)

        ev = captured["ev"]
        self.assertRegex(ev["confirm_id"], r"^cf_[0-9a-f]{8}$")
        self.assertEqual(ev["tool"], "delete_playlist")
        self.assertEqual(ev["action"], "delete_playlist")
        self.assertEqual(ev["count"], 2)
        self.assertEqual(ev["ttl_ms"], 60000)
        self.assertIn("深夜", ev["summary"])
        self.assertIn("2", ev["summary"])
        self.assertLessEqual(len(ev["summary"]), 120)
        self.assertEqual(ev["items"], ["晴天", "以父之名"])
        self.assertNotIn("key", ev)
        self.assertEqual(captured["status"], 200)
        self.assertEqual(captured["data"], {"ok": True, "accepted": True})

        tc = events[1]
        self.assertEqual(tc["id"], "call_del")
        self.assertEqual(tc["name"], "delete_playlist")
        self.assertEqual(tc["args"].get("id"), pid)
        tr = events[2]
        self.assertEqual(tr["id"], "call_del")
        self.assertEqual(tr["name"], "delete_playlist")
        self.assertIs(tr["ok"], True)
        self.assertEqual(tr["count"], 2)
        self.assertEqual(self.playlist_count(), 0)

        posts = self._post_prompts()
        self.assertEqual(len(posts), 2)
        last_msg = posts[1]["body"]["messages"][-1]
        self.assertEqual(last_msg["role"], "tool")
        payload = json.loads(last_msg["content"])
        self.assertIs(payload.get("ok"), True)

        with server.ASSISTANT_CONFIRMS_LOCK:
            self.assertEqual(server.ASSISTANT_CONFIRMS, {})
        self.assert_no_key(text, events)
        self.assertNotIn(str(self.out_dir), json.dumps(ev, ensure_ascii=False))
        # the confirm event is UI interaction only and never enters the chat history
        msgs = server.ASSISTANT_SESSIONS.get_messages("confirm-approve")
        self.assertNotIn("confirm_id", json.dumps(msgs, ensure_ascii=False))

    # =====================================================================
    # 2) reject -> no tool_call, cancelled tool_result, list intact
    # =====================================================================
    def test_02_reject_delete_playlist_no_tool_call(self):
        self.configure()
        pid = self.make_playlist("深夜", [{"rid": "1", "name": "晴天"}])
        STATE.script = [
            sse_step(tool_call_events("call_del", "delete_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("好的，已取消，列表还在。", "stop"), "[DONE]"]),
        ]

        def on_confirm(ev):
            self.jreq("POST", "/api/assistant/confirm", {
                "id": "confirm-reject", "confirm_id": ev["confirm_id"], "approve": False})

        status, _headers, events, text = self.sse_chat(
            "confirm-reject", "删掉《深夜》", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        types = self.squash_types(events)
        self.assertEqual(types, ["confirm", "tool_result", "delta", "done"])
        self.assertNotIn("tool_call", types)
        self.assert_seq_strictly_increasing(events)

        tr = events[1]
        self.assertEqual(tr["id"], "call_del")
        self.assertEqual(tr["name"], "delete_playlist")
        self.assertIs(tr["ok"], False)
        self.assertIs(tr["cancelled"], True)
        self.assertEqual(tr["error"], "用户已取消")
        self.assertEqual(self.playlist_count(), 1)

        posts = self._post_prompts()
        self.assertEqual(len(posts), 2)
        last_msg = posts[1]["body"]["messages"][-1]
        self.assertEqual(last_msg["role"], "tool")
        self.assertIn("cancelled", last_msg["content"])
        payload = json.loads(last_msg["content"])
        self.assertIs(payload.get("cancelled"), True)
        self.assert_no_key(text, events)

    # =====================================================================
    # 3) timeout -> cancelled tool_result, stale confirm_id -> 404
    # =====================================================================
    def test_03_timeout_cancels_and_stale_confirm_id_404(self):
        self.configure()
        pid = self.make_playlist("深夜", [{"rid": "1", "name": "晴天"}])
        STATE.script = [
            sse_step(tool_call_events("call_del", "delete_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("确认超时，什么也没做。", "stop"), "[DONE]"]),
        ]
        with mock.patch.object(server, "ASSISTANT_CONFIRM_TIMEOUT", 0.3):
            status, _headers, events, text = self.sse_chat("confirm-timeout", "删掉《深夜》")
        self.assertEqual(status, 200)
        types = self.squash_types(events)
        self.assertEqual(types, ["confirm", "tool_result", "delta", "done"])
        self.assertNotIn("tool_call", types)
        self.assert_seq_strictly_increasing(events)

        tr = events[1]
        self.assertIs(tr["ok"], False)
        self.assertIs(tr["cancelled"], True)
        self.assertEqual(tr["error"], "确认超时，已取消")
        cid = events[0]["confirm_id"]

        # the stale id can no longer be answered
        st, data, raw = self.jreq("POST", "/api/assistant/confirm", {
            "id": "confirm-timeout", "confirm_id": cid, "approve": True})
        self.assertEqual(st, 404, raw)
        self.assertEqual(data["error"], "确认已失效或不存在")
        self.assertEqual(self.playlist_count(), 1)
        with server.ASSISTANT_CONFIRMS_LOCK:
            self.assertEqual(server.ASSISTANT_CONFIRMS, {})
        self.assert_no_key(text, events)

    # =====================================================================
    # 4) POST /api/assistant/confirm validation
    # =====================================================================
    def test_04_confirm_endpoint_validation(self):
        self.configure()
        # no pending confirm at all
        st, data, _ = self.jreq("POST", "/api/assistant/confirm", {
            "id": "confirm-validate", "confirm_id": "cf_00000000", "approve": True})
        self.assertEqual(st, 404)
        self.assertEqual(data["error"], "确认已失效或不存在")

        pid = self.make_playlist("深夜", [{"rid": "1", "name": "晴天"}])
        STATE.script = [
            sse_step(tool_call_events("call_del", "delete_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("已删除。", "stop"), "[DONE]"]),
        ]
        results = {}

        def on_confirm(ev):
            cid = ev["confirm_id"]
            sid = "confirm-validate"
            results["wrong_sid"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": "someone-else", "confirm_id": cid, "approve": True})[:2]
            results["unknown_cid"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": "cf_deadbeef", "approve": True})[:2]
            results["missing_approve"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid})[:2]
            results["approve_str"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid, "approve": "yes"})[:2]
            results["approve_int"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid, "approve": 1})[:2]
            results["approve_none"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid, "approve": None})[:2]
            results["ok"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid, "approve": True})[:2]
            results["again"] = self.jreq("POST", "/api/assistant/confirm", {
                "id": sid, "confirm_id": cid, "approve": True})[:2]

        status, _h, events, _text = self.sse_chat(
            "confirm-validate", "删掉", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in events][:2], ["confirm", "tool_call"])

        for key in ("wrong_sid", "unknown_cid"):
            self.assertEqual(results[key][0], 404, key)
            self.assertEqual(results[key][1]["error"], "确认已失效或不存在")
        for key in ("missing_approve", "approve_str", "approve_int", "approve_none"):
            self.assertEqual(results[key][0], 400, key)
            self.assertFalse(results[key][1]["ok"])
        self.assertEqual(results["ok"][0], 200)
        self.assertEqual(results["ok"][1], {"ok": True, "accepted": True})
        self.assertEqual(results["again"][0], 404)
        self.assertEqual(results["again"][1]["error"], "确认已失效或不存在")
        # the accepted answer was the one that let the tool run
        self.assertIn("tool_call", [e["type"] for e in events])
        self.assertEqual(self.playlist_count(), 0)

    # =====================================================================
    # 5) /api/assistant/reset wakes a pending confirm as rejected
    # =====================================================================
    def test_05_reset_wakes_pending_confirm_without_deadlock(self):
        self.configure()
        pid = self.make_playlist("深夜", [{"rid": "1", "name": "晴天"}])
        STATE.script = [
            sse_step(tool_call_events("call_del", "delete_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("已取消。", "stop"), "[DONE]"]),
        ]
        got = {}

        def on_confirm(ev):
            st, data, raw = self.jreq("POST", "/api/assistant/reset", {"id": "confirm-reset"})
            got["reset_status"] = st
            got["reset_data"] = data

        status, _h, events, _text = self.sse_chat(
            "confirm-reset", "删掉", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        self.assertEqual(got["reset_status"], 200)
        self.assertEqual(got["reset_data"], {"ok": True})
        types = self.squash_types(events)
        self.assertEqual(types, ["confirm", "tool_result", "delta", "done"])
        self.assertNotIn("tool_call", types)
        self.assert_seq_strictly_increasing(events)
        tr = events[1]
        self.assertIs(tr["cancelled"], True)
        self.assertEqual(tr["error"], "用户已取消")
        self.assertEqual(self.playlist_count(), 1)  # list was NOT deleted
        with server.ASSISTANT_CONFIRMS_LOCK:
            self.assertEqual(server.ASSISTANT_CONFIRMS, {})

    # =====================================================================
    # 6) download_playlist confirm -> one songs job with >20 tracks
    # =====================================================================
    def test_06_download_playlist_confirm_makes_over_20_songs_job(self):
        self.configure()
        pid = self.make_playlist(
            "批量", [{"rid": f"P{i:02d}", "name": f"歌曲{i}"} for i in range(22)])
        STATE.script = [
            sse_step(tool_call_events("call_dl", "download_playlist",
                                      json.dumps({"id": pid}, ensure_ascii=False))),
            sse_step([delta_event("已开始下载 22 首。", "stop"), "[DONE]"]),
        ]
        seen = {}

        def on_confirm(ev):
            seen["ev"] = dict(ev)
            st, data, _raw = self.jreq("POST", "/api/assistant/confirm", {
                "id": "confirm-dl", "confirm_id": ev["confirm_id"], "approve": True})
            seen["status"] = st

        with mock.patch.object(server.Job, "start", lambda self: None):
            status, _h, events, text = self.sse_chat(
                "confirm-dl", "把整个列表都下了", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        self.assertEqual(self.squash_types(events),
                         ["confirm", "tool_call", "tool_result", "delta", "done"])
        self.assert_seq_strictly_increasing(events)
        ev = seen["ev"]
        self.assertEqual(ev["tool"], "download_playlist")
        self.assertEqual(ev["action"], "download_playlist")
        self.assertEqual(ev["count"], 22)
        self.assertIn("22", ev["summary"])
        self.assertLessEqual(len(ev["items"]), 5)
        self.assertEqual(seen["status"], 200)

        tr = events[2]
        self.assertIs(tr["ok"], True)
        self.assertEqual(tr["count"], 22)
        with server.JOBS_LOCK:
            jobs = list(server.JOBS.values())
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job.kind, "songs")
        self.assertEqual(job.snapshot()["total"], 22)
        self.assertEqual(len(job.items), 22)
        self.assertEqual(job.album["name"], "批量")
        self.assertGreater(job.snapshot()["total"], 20)
        # queued songs job -> every pending item reads as downloading
        d = self.jreq("GET", "/api/playlist?id=" + pid)[1]["playlist"]
        self.assertEqual(d["downloading"], 22)
        self.assert_no_key(text, events)

    # =====================================================================
    # 7) download_song / download_album are NOT gated by confirm
    # =====================================================================
    def test_07_download_song_needs_no_confirm(self):
        self.configure()
        STATE.script = [
            sse_step(tool_call_events("call_song", "download_song",
                                      json.dumps({"rid": "228908", "name": "晴天",
                                                  "artist": "周杰伦"}, ensure_ascii=False))),
            sse_step([delta_event("已开始下载晴天。", "stop"), "[DONE]"]),
        ]
        with mock.patch.object(server.Job, "start", lambda self: None):
            status, _h, events, text = self.sse_chat("confirm-song", "下载晴天")
        self.assertEqual(status, 200)
        types = self.squash_types(events)
        self.assertEqual(types, ["tool_call", "tool_result", "delta", "done"])
        self.assertNotIn("confirm", types)
        self.assertEqual(events[0]["name"], "download_song")
        self.assertIs(events[1]["ok"], True)
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 1)
        self.assert_no_key(text, events)

    def test_08_download_album_needs_no_confirm(self):
        self.configure()

        def fake_get_album(albumid):
            album = kuwo.Album("1293", "叶惠美", "周杰伦", 2, "2003-07-31", "阿尔发音乐", "")
            tracks = [
                kuwo.Track("228908", "晴天", "周杰伦", 269, 3, True),
                kuwo.Track("228909", "以父之名", "周杰伦", 342, 1, True),
            ]
            return album, tracks

        STATE.script = [
            sse_step(tool_call_events("call_album", "download_album",
                                      json.dumps({"albumid": "1293"}, ensure_ascii=False))),
            sse_step([delta_event("已创建专辑任务。", "stop"), "[DONE]"]),
        ]
        with mock.patch.object(kuwo, "get_album", fake_get_album), \
                mock.patch.object(server.Job, "start", lambda self: None):
            status, _h, events, text = self.sse_chat("confirm-album", "下载叶惠美")
        self.assertEqual(status, 200)
        types = self.squash_types(events)
        self.assertEqual(types, ["tool_call", "tool_result", "delta", "done"])
        self.assertNotIn("confirm", types)
        self.assertEqual(events[0]["name"], "download_album")
        self.assertIs(events[1]["ok"], True)
        with server.JOBS_LOCK:
            self.assertEqual(len(server.JOBS), 1)
            self.assertEqual(list(server.JOBS.values())[0].kind, "album")
        self.assert_no_key(text, events)

    # =====================================================================
    # 8) _execute_tool playlist tools: normal and error paths
    # =====================================================================
    def test_09_tool_layer_create_list_get_playlist(self):
        r = server._execute_tool("create_playlist", {
            "name": "工具列表",
            "items": [{"rid": "T1", "name": "晴天", "artist": "周杰伦"}],
        })
        self.assertIs(r["ok"], True, r)
        self.assertEqual(r["count"], 1)
        content = json.loads(r["content"])
        pid = content["id"]
        self.assertRegex(pid, r"^pl_[0-9a-f]{8}$")
        self.assertEqual(content["added"], 1)

        r = server._execute_tool("list_playlists", {})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 1)
        rows = json.loads(r["content"])["playlists"]
        self.assertEqual(rows[0]["id"], pid)
        self.assertEqual(rows[0]["name"], "工具列表")
        self.assertEqual(rows[0]["count"], 1)
        self.assertEqual(rows[0]["pending"], 1)

        r = server._execute_tool("get_playlist", {"id": pid})
        self.assertIs(r["ok"], True)
        body = json.loads(r["content"])
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["items"][0]["name"], "晴天")
        self.assertEqual(body["items"][0]["state"], "pending")
        # lookup by exact name also works when unambiguous
        r = server._execute_tool("get_playlist", {"name": "工具列表"})
        self.assertIs(r["ok"], True)
        self.assertEqual(json.loads(r["content"])["id"], pid)

        # error paths
        r = server._execute_tool("get_playlist", {})
        self.assertIs(r["ok"], False)
        self.assertIn("id 或 name", r["error"])
        r = server._execute_tool("get_playlist", {"name": "没有这个列表"})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("get_playlist", {"id": "pl_00000000"})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("create_playlist", {"name": ""})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("create_playlist", {"name": "x", "items": "bad"})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("no_such_tool", {})
        self.assertIs(r["ok"], False)
        self.assertIn("未知工具", r["error"])

    def test_10_tool_layer_add_remove_and_errors(self):
        r = server._execute_tool("create_playlist", {"name": "加歌"})
        pid = json.loads(r["content"])["id"]

        r = server._execute_tool("add_to_playlist", {
            "playlist_id": pid, "items": [{"rid": "T2", "name": "甲"}, {"rid": "T3", "name": "乙"}]})
        self.assertIs(r["ok"], True, r)
        self.assertEqual(r["count"], 2)
        self.assertEqual(json.loads(r["content"])["added"], 2)

        # duplicate -> added 0, skipped reported
        r = server._execute_tool("add_to_playlist", {"playlist_id": pid,
                                                      "items": [{"rid": "T2"}]})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 0)
        self.assertEqual(json.loads(r["content"])["skipped"][0]["key"], "T2")

        r = server._execute_tool("remove_from_playlist", {"id": pid, "keys": ["T2"]})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 1)
        self.assertEqual(json.loads(r["content"])["count"], 1)

        r = server._execute_tool("remove_from_playlist", {"id": pid})
        self.assertIs(r["ok"], False)
        self.assertIn("keys", r["error"])
        r = server._execute_tool("remove_from_playlist", {"id": pid, "all": True})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 1)
        self.assertEqual(self.playlist_count(), 1)  # clear != delete list

        # add errors
        r = server._execute_tool("add_to_playlist", {"playlist_id": "pl_00000000",
                                                      "items": [{"rid": "x"}]})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("add_to_playlist", {"items": [{"rid": "x"}]})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("add_to_playlist", {"playlist_id": pid, "items": []})
        self.assertIs(r["ok"], False)
        r = server._execute_tool("add_to_playlist", {"playlist_id": pid,
                                                      "items": [{"rid": f"z{i}"} for i in range(51)]})
        self.assertIs(r["ok"], False)
        self.assertIn("50", r["error"])

    def test_11_tool_layer_same_name_ambiguity_is_ok_false(self):
        for _ in range(2):
            self.make_playlist("同名")
        r = server._execute_tool("get_playlist", {"name": "同名"})
        self.assertIs(r["ok"], False)
        self.assertIn("多个同名", r["error"])
        self.assertEqual(r["error"].count("pl_"), 2)
        r = server._execute_tool("add_to_playlist", {"name": "同名",
                                                      "items": [{"rid": "X1"}]})
        self.assertIs(r["ok"], False)
        self.assertIn("多个同名", r["error"])
        # a single same-name list resolves fine (by name)
        r = server._execute_tool("create_playlist", {"name": "唯一"})
        self.assertIs(r["ok"], True)
        r = server._execute_tool("add_to_playlist", {"name": "唯一", "items": [{"rid": "U1"}]})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 1)
        r = server._execute_tool("get_playlist", {"name": "唯一"})
        self.assertIs(r["ok"], True)

    def test_12_tool_layer_get_playlist_truncates_30(self):
        r = server._execute_tool("create_playlist", {"name": "大列表"})
        pid = json.loads(r["content"])["id"]
        r = server._execute_tool("add_to_playlist", {
            "playlist_id": pid, "items": [{"rid": f"B{i:02d}", "name": f"歌{i}"} for i in range(35)]})
        self.assertIs(r["ok"], True)
        self.assertEqual(r["count"], 35)
        r = server._execute_tool("get_playlist", {"id": pid})
        body = json.loads(r["content"])
        self.assertEqual(len(body["items"]), 30)
        self.assertEqual(body["count"], 35)
        self.assertIs(body.get("truncated"), True)

    def test_13_tool_layer_download_playlist_errors(self):
        # unknown id -> ok:false
        r = server._execute_tool("download_playlist", {"id": "pl_00000000"})
        self.assertIs(r["ok"], False)
        # existing but nothing pending -> ok:false
        r = server._execute_tool("create_playlist", {"name": "空的"})
        pid = json.loads(r["content"])["id"]
        r = server._execute_tool("download_playlist", {"id": pid})
        self.assertIs(r["ok"], False)
        self.assertIn("没有待下载的曲目", r["error"])
        # busy -> ok:false with the friendly message
        server._execute_tool("add_to_playlist", {"playlist_id": pid, "items": [{"rid": "D1"}]})
        running = server.Job({"albumid": "", "name": "占位", "artist": "", "cover": ""},
                             [{"rid": "OTHER", "name": "x"}], kind="songs",
                             out_root=str(self.out_dir))
        running.status = "running"
        with server.JOBS_LOCK:
            server.JOBS[running.id] = running
        r = server._execute_tool("download_playlist", {"id": pid})
        self.assertIs(r["ok"], False)
        self.assertIn("已有下载任务", r["error"])

    def test_14_assistant_tool_specs_include_8_playlist_tools(self):
        names = [s["function"]["name"] for s in server.ASSISTANT_TOOL_SPECS]
        self.assertEqual(len(names), 14)
        for name in ("list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
                     "remove_from_playlist", "rename_playlist", "delete_playlist",
                     "download_playlist"):
            self.assertIn(name, names)
        self.assertEqual(set(server.ASSISTANT_CONFIRM_TOOLS),
                         {"remove_from_playlist", "delete_playlist", "download_playlist"})

    # =====================================================================
    # 9) remove_from_playlist confirm: all:true -> action clear_playlist
    # =====================================================================
    def test_15_remove_from_playlist_confirm_action_names(self):
        self.configure()
        pid = self.make_playlist("清理", [{"rid": "K1", "name": "甲"},
                                             {"rid": "K2", "name": "乙"},
                                             {"rid": "K3", "name": "丙"}])
        # plan/action naming for both variants
        plan = server._assistant_confirm_plan("remove_from_playlist", {"id": pid, "keys": ["K1"]})
        self.assertEqual(plan["action"], "remove_from_playlist")
        self.assertEqual(plan["count"], 1)
        plan = server._assistant_confirm_plan("remove_from_playlist", {"id": pid, "all": True})
        self.assertEqual(plan["action"], "clear_playlist")
        self.assertEqual(plan["count"], 3)

        STATE.script = [
            sse_step(tool_call_events("call_clr", "remove_from_playlist",
                                      json.dumps({"id": pid, "all": True}, ensure_ascii=False))),
            sse_step([delta_event("已清空。", "stop"), "[DONE]"]),
        ]
        seen = {}

        def on_confirm(ev):
            seen["ev"] = dict(ev)
            self.jreq("POST", "/api/assistant/confirm", {
                "id": "confirm-clear", "confirm_id": ev["confirm_id"], "approve": True})

        status, _h, events, _text = self.sse_chat("confirm-clear", "清空列表", on_confirm=on_confirm)
        self.assertEqual(status, 200)
        self.assertEqual(seen["ev"]["tool"], "remove_from_playlist")
        self.assertEqual(seen["ev"]["action"], "clear_playlist")
        self.assertEqual(seen["ev"]["count"], 3)
        self.assertEqual(self.squash_types(events),
                         ["confirm", "tool_call", "tool_result", "delta", "done"])
        self.assertEqual(events[1]["name"], "remove_from_playlist")
        self.assertIs(events[2]["ok"], True)
        # clear keeps the list itself
        detail = self.jreq("GET", "/api/playlist?id=" + pid)[1]["playlist"]
        self.assertEqual(detail["count"], 0)
        self.assertEqual(self.playlist_count(), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
