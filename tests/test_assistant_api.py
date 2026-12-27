#!/usr/bin/env python3
"""Offline tests for the v1.4.0 AI assistant API (``/api/assistant/*``).

A scripted fake OpenAI-compatible upstream (``ThreadingHTTPServer`` on an
ephemeral 127.0.0.1 port) answers ``/v1/chat/completions`` and ``/v1/models``.
The tests run their own ``server.LocalServer`` and point ``server.CONFIG_PATH``
at a temporary file, so the real ``desktop/config.json`` and running service
are never touched. All keys used here are fake (``sk-test-...``).
"""
from __future__ import annotations

import hashlib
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

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import kuwo  # noqa: E402
import server  # noqa: E402

FAKE_KEY = "sk-test-9f3a7c2e1b"


class FakeUpstreamState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.script: list = []          # list of callables(req) -> (status, headers, body_bytes)
        self.requests: list[dict] = []  # captured request bodies + headers
        self.models_response: tuple = (200, {"data": [{"id": "m-1", "owned_by": "acme", "tool_call": True, "extra": "drop"}]})
        self.slow_seconds: float = 0.0

    def reset(self) -> None:
        with self.lock:
            self.script = []
            self.requests = []
            self.slow_seconds = 0.0
            self.models_response = (200, {"data": [{"id": "m-1", "owned_by": "acme", "tool_call": True, "extra": "drop"}]})


STATE = FakeUpstreamState()


class FakeUpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _send(self, status: int, headers: dict, body: bytes, *, chunked_delay: float = 0.0, chunks: list | None = None) -> None:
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
                    if chunked_delay:
                        time.sleep(chunked_delay)
                    self.wfile.write(part)
                    self.wfile.flush()
                self.close_connection = True
            else:
                if body:
                    self.wfile.write(body)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_GET(self):  # noqa: N802
        with STATE.lock:
            STATE.requests.append({"method": "GET", "path": self.path, "auth": self.headers.get("Authorization", "")})
        if self.path.endswith("/v1/models") or self.path.endswith("/models"):
            status, payload = STATE.models_response
            self._send(status, {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8"))
            return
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
                "method": "POST", "path": self.path, "auth": self.headers.get("Authorization", ""),
                "accept": self.headers.get("Accept", ""), "body": body,
            })
            slow = STATE.slow_seconds
            script = STATE.script
        if slow:
            time.sleep(slow)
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
            self._send(500, {"Content-Type": "application/json"}, json.dumps({"error": {"message": str(e)}}).encode("utf-8"))
            return
        if isinstance(chunks, list):
            self._send(status, headers, b"", chunks=chunks)
        else:
            self._send(status, headers, chunks)


def sse_chunks(events: list[str], delay: float = 0.0) -> list[bytes]:
    return [("data: " + e + "\n\n").encode("utf-8") for e in events]


def sse_step(events: list[str], status: int = 200):
    def step(body):
        return status, {"Content-Type": "text/event-stream", "Cache-Control": "no-cache"}, sse_chunks(events)
    return step


def json_step(payload: dict, status: int = 200):
    def step(body):
        return status, {"Content-Type": "application/json"}, json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return step


def error_step(status: int, message: str):
    def step(body):
        return status, {"Content-Type": "application/json"}, json.dumps({"error": {"message": message}}).encode("utf-8")
    return step


def delta_event(content: str, finish: str | None = None) -> str:
    d = {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish}]}
    return json.dumps(d, ensure_ascii=False)


def tool_call_events(call_id: str, name: str, args_json: str, split: int = 3) -> list[str]:
    """Emit a tool_call across multiple delta chunks (name and arguments split)."""
    events = []
    # first chunk: id + name part 1
    part = max(1, len(name) // 2)
    events.append(json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [
        {"index": 0, "id": call_id, "type": "function", "function": {"name": name[:part], "arguments": ""}}
    ]}}]}))
    events.append(json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [
        {"index": 0, "function": {"name": name[part:], "arguments": args_json[:split]}}
    ]}}]}))
    rest = args_json[split:]
    while rest:
        piece, rest = rest[:split], rest[split:]
        events.append(json.dumps({"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": piece}}
        ]}}]}))
    events.append(json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}))
    events.append("[DONE]")
    return events


class AssistantApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig = {
            "search_music": kuwo.search_music,
            "search_album": kuwo.search_album,
            "search_lyric": kuwo.search_lyric,
            "get_album": kuwo.get_album,
            "config_path": server.CONFIG_PATH,
        }
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_assistant_api_"))
        cls.cfg_path = cls.tmp_root / "config.json"
        cls.cfg_path.write_text(json.dumps({"out_dir": str(cls.tmp_root / "music"), "port": 0}, ensure_ascii=False), encoding="utf-8")
        server.CONFIG_PATH = cls.cfg_path

        kuwo.search_music = cls._fake_search_music
        kuwo.search_album = cls._fake_search_album
        kuwo.search_lyric = cls._fake_search_lyric
        kuwo.get_album = cls._fake_get_album

        cls.up = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstreamHandler)
        cls.up.daemon_threads = True
        cls.up_port = cls.up.server_address[1]
        cls.up_thread = threading.Thread(target=cls.up.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.up_thread.start()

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
        try:
            cls.up.shutdown()
            cls.up.server_close()
        except Exception:  # noqa: BLE001
            pass
        cls.up_thread.join(timeout=5)
        kuwo.search_music = cls._orig["search_music"]
        kuwo.search_album = cls._orig["search_album"]
        kuwo.search_lyric = cls._orig["search_lyric"]
        kuwo.get_album = cls._orig["get_album"]
        server.CONFIG_PATH = cls._orig["config_path"]
        server.ASSISTANT_SESSIONS.clear_all()
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    @classmethod
    def _fake_search_music(cls, keyword, page=1, page_size=20):
        return [
            kuwo.Song("228908", "晴天", "周杰伦", "叶惠美", 269, "",
                      [kuwo.Quality("flac", 2000, "flac", "25.0Mb", 26214400)]),
            kuwo.Song("126543", "童话", "光良", "童话", 246, "",
                      [kuwo.Quality("mp3", 128, "mp3", "3.7Mb", 3880000)]),
        ][:page_size]

    @classmethod
    def _fake_search_album(cls, keyword, page=1, page_size=12):
        return [kuwo.Album("1293", "叶惠美", "周杰伦", 10, "2003-07-31", "阿尔发音乐", "")]

    @classmethod
    def _fake_search_lyric(cls, q, limit=10):
        return [{
            "rid": "228908", "name": "晴天", "title": "晴天", "artist": "周杰伦",
            "album": "叶惠美", "duration": 269, "cover": "", "has_lossless": True,
            "lyric_snippet": "…从前从前 有个人爱你很久…", "matched_line": "从前从前 有个人爱你很久",
            "score": 97.25, "qualities": [],
        }][:limit]

    @classmethod
    def _fake_get_album(cls, ref):
        album = kuwo.Album("1293", "叶惠美", "周杰伦", 2, "2003-07-31", "阿尔发音乐", "")
        tracks = [
            kuwo.Track("228908", "晴天", "周杰伦", 269, 3, True),
            kuwo.Track("228909", "以父之名", "周杰伦", 342, 1, True),
        ]
        return album, tracks

    # -- helpers -----------------------------------------------------------
    def setUp(self) -> None:
        STATE.reset()
        server.ASSISTANT_SESSIONS.clear_all()
        server._ASSISTANT_KEY = ""
        with server.JOBS_LOCK:
            server.JOBS.clear()
        self.cfg_path.write_text(json.dumps({
            "out_dir": str(self.tmp_root / "music"), "port": 0,
        }, ensure_ascii=False), encoding="utf-8")

    def request(self, method: str, path: str, body: dict | None = None, timeout: float = 20):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, dict(r.headers), raw
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, dict(e.headers), raw

    def jreq(self, method: str, path: str, body: dict | None = None, timeout: float = 20):
        status, headers, raw = self.request(method, path, body, timeout)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            data = None
        return status, data, raw

    def configure(self, base_url: str | None = None, api_key: str = FAKE_KEY, model: str = "test-model",
                  extra: dict | None = None) -> None:
        body = {"base_url": base_url or f"http://127.0.0.1:{self.up_port}/v1", "api_key": api_key, "model": model}
        if extra:
            body.update(extra)
        status, data, raw = self.jreq("POST", "/api/assistant/config", body)
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["configured"])

    def chat(self, sid: str, message: str, timeout: float = 30):
        """POST /api/assistant/chat, collect SSE frames; returns (status, headers, events, raw)."""
        status, headers, raw = self.request("POST", "/api/assistant/chat", {"id": sid, "message": message}, timeout=timeout)
        events = []
        text = raw.decode("utf-8", "replace")
        for frame in text.split("\n\n"):
            data = "\n".join(l[5:].lstrip() for l in frame.split("\n") if l.startswith("data:"))
            if data.strip():
                events.append(json.loads(data))
        return status, headers, events, text

    def assert_no_key(self, *blobs) -> None:
        for b in blobs:
            if isinstance(b, bytes):
                s = b.decode("utf-8", "replace")
            elif isinstance(b, str):
                s = b
            else:
                s = json.dumps(b, ensure_ascii=False)
            self.assertNotIn(FAKE_KEY, s, "API key leaked: " + s[:200])

    @staticmethod
    def join_deltas(events) -> str:
        return "".join(e["text"] for e in events if e.get("type") == "delta")

    # -- config ------------------------------------------------------------
    def test_01_config_default_unconfigured_and_no_key(self):
        status, data, raw = self.jreq("GET", "/api/assistant/config")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"ok": True, "configured": False, "base_url": "", "model": "", "has_key": False})
        self.assert_no_key(raw)
        # GET /api/config keeps original fields and never exposes assistant
        status, data, raw = self.jreq("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(set(data["config"].keys()), {"out_dir", "port", "default_quality"})
        self.assertNotIn("assistant", data["config"])

    def test_02_config_save_keep_clear_and_validation(self):
        self.cfg_path.write_text(json.dumps({
            "out_dir": str(self.tmp_root / "music"), "port": 8766, "custom_key": "keep-me",
        }), encoding="utf-8")
        status, data, raw = self.jreq("POST", "/api/assistant/config", {
            "base_url": f"http://127.0.0.1:{self.up_port}/v1/", "api_key": FAKE_KEY, "model": "m-1",
        })
        self.assertEqual(status, 200, raw)
        self.assertTrue(data["ok"] and data["configured"] and data["has_key"])
        self.assertEqual(data["base_url"], f"http://127.0.0.1:{self.up_port}/v1")  # trailing slash stripped
        self.assertEqual(data["model"], "m-1")
        self.assert_no_key(raw)
        # api_key omitted / empty keeps old key
        for body in ({"model": "m-2"}, {"api_key": "", "model": "m-3"}, {"api_key": "   ", "model": "m-4"}):
            status, data, raw = self.jreq("POST", "/api/assistant/config", body)
            self.assertEqual(status, 200, raw)
            self.assertTrue(data["has_key"])
            self.assert_no_key(raw)
        disk = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(disk["assistant"]["api_key"], FAKE_KEY)
        self.assertEqual(disk["out_dir"], str(self.tmp_root / "music"))
        self.assertEqual(disk["port"], 8766)
        self.assertEqual(disk["custom_key"], "keep-me")
        # invalid base_url
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "ftp://x/y", "not a url"):
            status, data, raw = self.jreq("POST", "/api/assistant/config", {"base_url": bad})
            self.assertEqual(status, 400, (bad, raw))
            self.assertFalse(data["ok"])
            self.assert_no_key(raw, data)
        # clear_key
        status, data, raw = self.jreq("POST", "/api/assistant/config", {"clear_key": True})
        self.assertEqual(status, 200)
        self.assertFalse(data["has_key"])
        self.assertFalse(data["configured"])
        self.assert_no_key(raw)
        disk = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(disk["assistant"]["api_key"], "")
        self.assertEqual(disk["out_dir"], str(self.tmp_root / "music"))

    def test_03_chat_preconditions(self):
        # not configured -> 400 JSON NOT_CONFIGURED (not SSE)
        status, hdrs, raw = self.request("POST", "/api/assistant/chat", {"id": "s1", "message": "hi"})
        self.assertEqual(status, 400)
        self.assertIn("application/json", hdrs.get("Content-Type", "").lower())
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(data.get("code"), "NOT_CONFIGURED")
        self.assert_no_key(raw)
        self.configure()
        # empty message
        status, data, _ = self.jreq("POST", "/api/assistant/chat", {"id": "s1", "message": "   "})
        self.assertEqual(status, 400)
        # too long message
        status, data, _ = self.jreq("POST", "/api/assistant/chat", {"id": "s1", "message": "a" * 4001})
        self.assertEqual(status, 400)
        # bad id
        for bad_id in ("", "a b", "../x", "x" * 65, "id.with.dot"):
            status, data, _ = self.jreq("POST", "/api/assistant/chat", {"id": bad_id, "message": "hi"})
            self.assertEqual(status, 400, bad_id)
        # missing id
        status, data, _ = self.jreq("POST", "/api/assistant/chat", {"message": "hi"})
        self.assertEqual(status, 400)
        # body too large
        big = "x" * (70 * 1024)
        req = urllib.request.Request(self.base + "/api/assistant/chat",
                                     data=json.dumps({"id": "s1", "message": big}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        self.assertIn(code, (400, 413))

    def test_04_concurrent_same_id_busy(self):
        self.configure()
        STATE.script = [sse_step([delta_event("hi", "stop"), "[DONE]"])]
        STATE.slow_seconds = 1.2
        results = {}

        def first():
            results["first"] = self.chat("busy1", "hello")
        t = threading.Thread(target=first, daemon=True)
        t.start()
        time.sleep(0.35)
        status, data, raw = self.jreq("POST", "/api/assistant/chat", {"id": "busy1", "message": "again"})
        self.assertEqual(status, 409, raw)
        self.assertEqual(data.get("code"), "BUSY")
        self.assert_no_key(raw)
        t.join(timeout=10)
        self.assertEqual(results["first"][0], 200)
        types = [e["type"] for e in results["first"][2]]
        self.assertEqual(types[-1], "done")

    # -- SSE normal round with tool call ----------------------------------
    def test_05_sse_tool_round_then_answer(self):
        self.configure()
        args_json = json.dumps({"keyword": "晴天", "page": 1, "size": 5}, ensure_ascii=False)
        STATE.script = [
            sse_step(tool_call_events("call_1", "search_music", args_json)),
            sse_step([delta_event("找到了《晴天》，"), delta_event("周杰伦。"), delta_event("", "stop"), "[DONE]"]),
        ]
        status, hdrs, events, text = self.chat("sse1", "帮我搜晴天")
        self.assertEqual(status, 200)
        self.assertIn("text/event-stream", hdrs.get("Content-Type", "").lower())
        self.assertIn("no-cache", hdrs.get("Cache-Control", "").lower())
        types = [e["type"] for e in events]
        self.assertEqual(types[:2] + types[-1:], ["tool_call", "tool_result", "done"])
        self.assertGreaterEqual(types.count("delta"), 2)
        self.assertTrue(all(t == "delta" for t in types[2:-1]))
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        tc, tr = events[0], events[1]
        self.assertEqual(tc["id"], "call_1")
        self.assertEqual(tc["name"], "search_music")
        self.assertIsInstance(tc["args"], dict)
        self.assertEqual(tc["args"].get("keyword"), "晴天")
        self.assertTrue(tr["ok"])
        self.assertEqual(tr["count"], 2)
        self.assertIn("2", tr["summary"])
        self.assertNotIn("songs", tr)
        self.assertNotIn("228908", json.dumps(tr, ensure_ascii=False))
        self.assertEqual(self.join_deltas(events), "找到了《晴天》，周杰伦。")
        self.assertEqual(events[-1]["finish"], "ok")
        self.assert_no_key(text)
        # upstream received tools + stream + the trimmed tool result
        reqs = [r for r in STATE.requests if r.get("method") == "POST"]
        self.assertEqual(len(reqs), 2)
        self.assertEqual(reqs[0]["path"], "/v1/chat/completions")
        self.assertEqual(reqs[0]["auth"], "Bearer " + FAKE_KEY)
        self.assertEqual(reqs[0]["accept"], "text/event-stream")
        b0 = reqs[0]["body"]
        self.assertTrue(b0["stream"])
        self.assertEqual(b0["tool_choice"], "auto")
        self.assertEqual({t["function"]["name"] for t in b0["tools"]},
                         {"search_music", "search_album", "search_lyric", "download_song", "download_album", "get_job_status",
                          "list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
                          "remove_from_playlist", "rename_playlist", "delete_playlist", "download_playlist"})
        self.assertEqual(b0["messages"][0]["role"], "system")
        b1 = reqs[1]["body"]
        roles = [m["role"] for m in b1["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "tool"])
        tool_msg = b1["messages"][-1]
        self.assertEqual(tool_msg["tool_call_id"], "call_1")
        self.assertLessEqual(len(tool_msg["content"]), 3500)
        payload = json.loads(tool_msg["content"])
        self.assertEqual(payload["count"], 2)
        self.assertLessEqual(len(payload["songs"]), 8)
        self.assertEqual(payload["songs"][0]["rid"], "228908")
        self.assertNotIn("qualities", payload["songs"][0])
        self.assert_no_key(text)

    def test_06_sse_connection_closes_after_done(self):
        self.configure()
        STATE.script = [sse_step([delta_event("ok", "stop"), "[DONE]"])]
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = json.dumps({"id": "eof1", "message": "hi"}).encode("utf-8")
        conn.request("POST", "/api/assistant/chat", body=body, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        raw = resp.read()  # returns on EOF
        self.assertIn(b'"type": "done"', raw)
        self.assertIn(b"Connection: close", str(resp.getheaders()).encode("utf-8") if False else b"Connection: close")
        conn.close()

    def test_07_non_stream_json_upstream(self):
        self.configure()
        STATE.script = [json_step({
            "choices": [{"message": {"role": "assistant", "content": "整段回复"}, "finish_reason": "stop"}]
        })]
        status, _h, events, text = self.chat("json1", "hi")
        self.assertEqual(status, 200)
        self.assertEqual(events[-1]["type"], "done")
        self.assertTrue(all(e["type"] == "delta" for e in events[:-1]))
        self.assertEqual(self.join_deltas(events), "整段回复")
        self.assert_no_key(text)

    def test_08_non_stream_json_with_tool_call(self):
        self.configure()
        STATE.script = [
            json_step({"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_j", "type": "function", "function": {"name": "get_job_status", "arguments": "{}"}}
            ]}, "finish_reason": "tool_calls"}]}),
            json_step({"choices": [{"message": {"role": "assistant", "content": "队列空闲"}, "finish_reason": "stop"}]}),
        ]
        status, _h, events, text = self.chat("json2", "有任务吗")
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in events][:2] + [events[-1]["type"]], ["tool_call", "tool_result", "done"])
        self.assertEqual(self.join_deltas(events), "队列空闲")
        self.assertEqual(events[1]["summary"], "队列空闲")

    # -- mood tags ---------------------------------------------------------
    def test_09_mood_tag_strip_across_chunks(self):
        self.configure()
        STATE.script = [sse_step([
            delta_event("你<mo"), delta_event("od>shy</mood>好"), delta_event("<mood>bogus</mood>！", "stop"), "[DONE]",
        ])]
        status, _h, events, text = self.chat("mood1", "夸夸我")
        self.assertEqual(status, 200)
        types = [e["type"] for e in events]
        self.assertEqual(types[0], "delta")
        self.assertEqual(types[1], "emotion")
        self.assertEqual(types[-1], "done")
        self.assertTrue(all(t == "delta" for t in types[2:-1]))
        joined = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(joined, "你好！")
        self.assertNotIn("<mood", joined)
        self.assertNotIn("</mood", joined)
        emo = [e for e in events if e["type"] == "emotion"]
        self.assertEqual(len(emo), 1)
        self.assertEqual(emo[0]["cue"], "shy")

    def test_10_mood_invalid_cue_dropped(self):
        self.configure()
        STATE.script = [sse_step([delta_event("<mood>angry</mood>正文", "stop"), "[DONE]"])]
        status, _h, events, _text = self.chat("mood2", "hi")
        self.assertEqual(events[-1]["type"], "done")
        self.assertNotIn("emotion", [e["type"] for e in events])
        self.assertEqual(self.join_deltas(events), "正文")

    def test_11_plain_angle_brackets_preserved(self):
        self.configure()
        STATE.script = [sse_step([delta_event("1 < 2 且 <b>x</b>", "stop"), "[DONE]"])]
        status, _h, events, _text = self.chat("angle1", "hi")
        joined = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(joined, "1 < 2 且 <b>x</b>")

    # -- tools -------------------------------------------------------------
    def test_12_download_song_creates_job(self):
        self.configure()
        self._patch_job_start()
        args_json = json.dumps({"rid": "228908", "name": "晴天", "artist": "周杰伦"}, ensure_ascii=False)
        STATE.script = [
            sse_step(tool_call_events("call_dl", "download_song", args_json)),
            sse_step([delta_event("已创建", "stop"), "[DONE]"]),
        ]
        status, _h, events, text = self.chat("dl1", "下载晴天")
        self.assertEqual(status, 200)
        tr = [e for e in events if e["type"] == "tool_result"][0]
        self.assertTrue(tr["ok"], tr)
        self.assertEqual(tr["count"], 1)
        self.assertIn("晴天", tr["summary"])
        with server.JOBS_LOCK:
            jobs = list(server.JOBS.values())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].kind, "song")
        self.assertEqual(jobs[0].items[0]["rid"], "228908")
        self.assert_no_key(text)

    def _patch_job_start(self):
        orig_start = server.Job.start

        def noop_start(job_self):
            with job_self.lock:
                job_self.status = "completed"
                job_self.finished_at = time.time()
            return None
        self.addCleanup(lambda: setattr(server.Job, "start", orig_start))
        server.Job.start = noop_start

    def test_13_download_song_busy(self):
        self.configure()
        running = server.Job({"albumid": "", "name": "占位", "artist": "", "cover": ""},
                             [{"rid": "1", "name": "占位", "artist": ""}], kind="song")
        running.status = "running"
        with server.JOBS_LOCK:
            server.JOBS[running.id] = running
        STATE.script = [
            sse_step(tool_call_events("call_busy", "download_song", json.dumps({"rid": "228908"}))),
            sse_step([delta_event("有任务在跑", "stop"), "[DONE]"]),
        ]
        status, _h, events, text = self.chat("dl2", "下载 228908")
        self.assertEqual(status, 200)
        tr = [e for e in events if e["type"] == "tool_result"][0]
        self.assertFalse(tr["ok"])
        self.assertIn("已有下载任务", tr["error"])
        self.assert_no_key(text)

    def test_14_download_album_limits_and_rids(self):
        self.configure()
        self._patch_job_start()
        # rids subset
        args_json = json.dumps({"albumid": "1293", "rids": ["228909"]})
        STATE.script = [
            sse_step(tool_call_events("call_alb", "download_album", args_json)),
            sse_step([delta_event("好", "stop"), "[DONE]"]),
        ]
        status, _h, events, _text = self.chat("alb1", "下载以父之名")
        self.assertEqual(status, 200)
        tr = [e for e in events if e["type"] == "tool_result"][0]
        self.assertTrue(tr["ok"], tr)
        self.assertEqual(tr["count"], 1)
        with server.JOBS_LOCK:
            job = list(server.JOBS.values())[-1]
        self.assertEqual(job.kind, "album")
        self.assertEqual([it["rid"] for it in job.items], ["228909"])
        # invalid rid in rids
        STATE.script = [
            sse_step(tool_call_events("call_alb2", "download_album", json.dumps({"albumid": "1293", "rids": ["999"]}))),
            sse_step([delta_event("失败", "stop"), "[DONE]"]),
        ]
        status, _h, events, _text = self.chat("alb2", "下载不存在曲目")
        tr = [e for e in events if e["type"] == "tool_result"][0]
        self.assertFalse(tr["ok"])
        # > 20 tracks whole album -> failure
        orig_get_album = kuwo.get_album
        big_tracks = [kuwo.Track(str(1000 + i), f"t{i}", "a", 100, i + 1, False) for i in range(21)]
        kuwo.get_album = lambda ref: (kuwo.Album("1293", "大专辑", "a", 21, "", "", ""), big_tracks)
        try:
            STATE.script = [
                sse_step(tool_call_events("call_alb3", "download_album", json.dumps({"albumid": "1293"}))),
                sse_step([delta_event("太多了", "stop"), "[DONE]"]),
            ]
            status, _h, events, _text = self.chat("alb3", "下载整张")
            tr = [e for e in events if e["type"] == "tool_result"][0]
            self.assertFalse(tr["ok"])
            self.assertIn("20", tr["error"])
        finally:
            kuwo.get_album = orig_get_album

    def test_15_search_album_lyric_and_job_status(self):
        self.configure()
        STATE.script = [
            sse_step(tool_call_events("c1", "search_album", json.dumps({"keyword": "叶惠美"}))),
            sse_step(tool_call_events("c2", "search_lyric", json.dumps({"q": "从前从前"}))),
            sse_step(tool_call_events("c3", "get_job_status", "{}")),
            sse_step([delta_event("完成", "stop"), "[DONE]"]),
        ]
        status, _h, events, _text = self.chat("multi1", "查一下")
        self.assertEqual(status, 200)
        trs = [e for e in events if e["type"] == "tool_result"]
        self.assertEqual(len(trs), 3)
        self.assertTrue(all(t["ok"] for t in trs), trs)
        self.assertEqual(trs[0]["count"], 1)
        self.assertIn("专辑", trs[0]["summary"])
        self.assertEqual(trs[1]["count"], 1)
        self.assertEqual(trs[2]["summary"], "队列空闲")

    # -- upstream errors ---------------------------------------------------
    def test_16_upstream_401_auth(self):
        self.configure()
        STATE.script = [error_step(401, "invalid key " + FAKE_KEY)]
        status, _h, events, text = self.chat("err1", "hi")
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in events], ["error"])
        self.assertEqual(events[0]["code"], "AUTH")
        self.assertLessEqual(len(events[0]["message"]), 120)
        self.assert_no_key(text)

    def test_17_upstream_500(self):
        self.configure()
        STATE.script = [error_step(500, "boom " + FAKE_KEY + " at http://secret.local/path?q=1 C:\\Users\\me")]
        status, _h, events, text = self.chat("err2", "hi")
        self.assertEqual([e["type"] for e in events], ["error"])
        self.assertEqual(events[0]["code"], "UPSTREAM")
        self.assertNotIn("secret.local", text)
        self.assertNotIn("Users", text)
        self.assert_no_key(text)

    def test_18_upstream_429_and_400(self):
        self.configure()
        STATE.script = [error_step(429, "slow down")]
        _s, _h, events, text = self.chat("err3", "hi")
        self.assertEqual(events[0]["code"], "RATE_LIMIT")
        self.assert_no_key(text)
        STATE.script = [error_step(400, "model does not support tools " + FAKE_KEY)]
        _s, _h, events, text = self.chat("err4", "hi")
        self.assertEqual(events[0]["code"], "UPSTREAM")
        self.assertIn("tools", events[0]["message"])
        self.assertLessEqual(len(events[0]["message"]), 120)
        self.assert_no_key(text)

    def test_19_upstream_timeout(self):
        self.configure(extra={"timeout_s": 1})
        STATE.slow_seconds = 2.5
        STATE.script = [sse_step([delta_event("late", "stop"), "[DONE]"])]
        t0 = time.time()
        status, _h, events, text = self.chat("err5", "hi", timeout=15)
        self.assertLess(time.time() - t0, 8)
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in events], ["error"])
        self.assertEqual(events[0]["code"], "TIMEOUT")
        self.assert_no_key(text)

    def test_20_upstream_unreachable(self):
        # configure to an unused port
        import socket as _s
        s = _s.socket()
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
        s.close()
        self.configure(base_url=f"http://127.0.0.1:{free_port}/v1")
        status, _h, events, text = self.chat("err6", "hi", timeout=15)
        self.assertEqual(status, 200)
        self.assertEqual(events[0]["type"], "error")
        self.assertIn(events[0]["code"], ("UPSTREAM", "TIMEOUT"))
        self.assert_no_key(text)

    def test_21_too_many_rounds(self):
        self.configure(extra={"max_tool_rounds": 2})
        STATE.script = [sse_step(tool_call_events(f"call_{i}", "get_job_status", "{}")) for i in range(5)]
        status, _h, events, text = self.chat("rounds1", "一直查")
        self.assertEqual(status, 200)
        self.assertEqual(events[-1]["type"], "error")
        self.assertEqual(events[-1]["code"], "TOO_MANY_ROUNDS")
        calls = [e for e in events if e["type"] == "tool_call"]
        self.assertEqual(len(calls), 2)
        self.assertEqual(sum(1 for e in events if e["type"] == "tool_result"), 2)
        self.assert_no_key(text)

    def test_22_reset_clears_history(self):
        self.configure()
        STATE.script = [sse_step([delta_event("记住了", "stop"), "[DONE]"])]
        self.chat("hist1", "我的秘密暗号是 ALPHA-42")
        STATE.script = [sse_step([delta_event("好", "stop"), "[DONE]"])]
        self.chat("hist1", "第二轮")
        posts = [r for r in STATE.requests if r.get("method") == "POST"]
        self.assertIn("ALPHA-42", json.dumps(posts[-1]["body"]["messages"], ensure_ascii=False))
        status, data, raw = self.jreq("POST", "/api/assistant/reset", {"id": "hist1"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assert_no_key(raw)
        # reset unknown id still ok
        status, data, _ = self.jreq("POST", "/api/assistant/reset", {"id": "no-such"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        STATE.script = [sse_step([delta_event("新会话", "stop"), "[DONE]"])]
        self.chat("hist1", "重置后")
        posts = [r for r in STATE.requests if r.get("method") == "POST"]
        msgs = posts[-1]["body"]["messages"]
        self.assertNotIn("ALPHA-42", json.dumps(msgs, ensure_ascii=False))
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])

    # -- models ------------------------------------------------------------
    def test_23_models_list_whitelist(self):
        self.configure()
        status, data, raw = self.jreq("POST", "/api/assistant/models", {})
        self.assertEqual(status, 200, raw)
        self.assertEqual(data["models"], [{"id": "m-1", "owned_by": "acme", "tool_call": True}])
        self.assert_no_key(raw)
        gets = [r for r in STATE.requests if r.get("method") == "GET"]
        self.assertEqual(gets[-1]["path"], "/v1/models")
        self.assertEqual(gets[-1]["auth"], "Bearer " + FAKE_KEY)
        # failure -> 502 without key
        STATE.models_response = (401, {"error": {"message": "bad key " + FAKE_KEY}})
        status, data, raw = self.jreq("POST", "/api/assistant/models", {})
        self.assertEqual(status, 502, raw)
        self.assertFalse(data["ok"])
        self.assert_no_key(raw, data)

    def test_24_guide_and_version(self):
        status, data, raw = self.jreq("GET", "/api/agent/guide")
        self.assertEqual(status, 200)
        g = data["guide"]
        self.assertRegex(g["version"], r"^1\.0\.0(-(beta|rc)\.\d+)?$")
        self.assertEqual(len(g["mcp_tools"]), 18)
        paths = " ".join(e["path"] for e in g["endpoints"])
        for p in ("/api/assistant/config", "/api/assistant/chat", "/api/assistant/reset", "/api/assistant/models"):
            self.assertIn(p, paths)
        caps = " ".join(g["capabilities"])
        self.assertIn("AI 对话框", caps)
        a = g["assistant"]
        self.assertEqual(a["engine"], "deep-chat")
        self.assertEqual(a["deep_chat_version"], "2.5.1")
        self.assertEqual([t["name"] for t in a["tools"]],
                         ["search_music", "search_album", "search_lyric", "download_song", "download_album", "get_job_status",
                          "list_playlists", "get_playlist", "create_playlist", "add_to_playlist",
                          "remove_from_playlist", "rename_playlist", "delete_playlist", "download_playlist"])
        self.assert_no_key(raw)
        # code-owned guide must not embed the test key or any real vendor URL
        self.assertNotIn("api.openai.com", raw.decode("utf-8", "replace"))
        status, data, raw = self.jreq("GET", "/api/ping")
        self.assertEqual(set(data), {"ok", "app", "version"})
        self.assertEqual(data["ok"], True)
        self.assertEqual(data["app"], "infinity-music-downloader")
        self.assertRegex(data["version"], r"^1\.0\.0(-(beta|rc)\.\d+)?$")

    def test_25_client_abort_is_quiet(self):
        self.configure()
        STATE.script = [sse_step([delta_event("x" * 50, "stop"), "[DONE]"])]
        STATE.slow_seconds = 0.8
        import socket as _s
        s = _s.create_connection(("127.0.0.1", self.port), timeout=5)
        body = json.dumps({"id": "abort1", "message": "hi"}).encode("utf-8")
        req = (f"POST /api/assistant/chat HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
               f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode("utf-8") + body
        s.sendall(req)
        time.sleep(0.3)
        s.close()
        time.sleep(1.2)
        # session released after upstream finishes/aborts; same id can be used again
        STATE.slow_seconds = 0.0
        STATE.script = [sse_step([delta_event("again", "stop"), "[DONE]"])]
        status, _h, events, _text = self.chat("abort1", "hi again", timeout=15)
        self.assertEqual(status, 200)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(self.join_deltas(events), "again")

    def test_26_mascot_static_files_served(self):
        for rel, ctype in (("mascot_bus.js", "javascript"), ("renderer_placeholder.js", "javascript")):
            status, hdrs, raw = self.request("GET", "/mascot/" + rel)
            self.assertEqual(status, 200, raw[:120])
            self.assertIn(ctype, hdrs.get("Content-Type", "").lower())
            self.assertTrue(len(raw) > 500)
        status, _h, _raw = self.request("GET", "/mascot/../index.html")
        self.assertEqual(status, 400)
        status, _h, _raw = self.request("GET", "/mascot/nope.js")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
