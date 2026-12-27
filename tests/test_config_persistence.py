"""配置持久化健壮性 + 默认下载质量测试（config_store / server 配置接口）。

不碰真实 config.json：全部在临时目录里跑（server.CONFIG_PATH 指向 tmp）。
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
sys.path.insert(0, str(DESKTOP))

import config_store  # noqa: E402
import server  # noqa: E402


class ConfigStoreUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="imd_cfgstore_"))
        self.path = self.tmp / "config.json"
        self.lock = threading.Lock()

    def test_missing_file_returns_defaults(self):
        cfg = config_store.load_config(self.path)
        self.assertEqual(cfg["default_quality"], "auto")
        self.assertEqual(cfg["port"], config_store.DEFAULT_PORT)
        self.assertIn("Music", cfg["out_dir"])
        self.assertEqual(cfg["assistant"]["api_key"], "")

    def test_normalize_quality_invalid_falls_back(self):
        for bad in ("", None, "bogus", 123, "FLAC "):
            if bad == "FLAC ":
                self.assertEqual(config_store.normalize_quality(bad), "flac")
            else:
                self.assertEqual(config_store.normalize_quality(bad), "auto", bad)
        for q in ("auto", "flac", "mp3_320", "mp3_128"):
            self.assertEqual(config_store.normalize_quality(q), q)

    def test_parse_port_tolerant(self):
        self.assertEqual(config_store.parse_port(8766), 8766)
        self.assertEqual(config_store.parse_port("8766"), 8766)
        self.assertEqual(config_store.parse_port(" 8767 "), 8767)
        self.assertEqual(config_store.parse_port("abc"), config_store.DEFAULT_PORT)
        self.assertEqual(config_store.parse_port(0), config_store.DEFAULT_PORT)
        self.assertEqual(config_store.parse_port(70000), config_store.DEFAULT_PORT)
        self.assertEqual(config_store.parse_port(None), config_store.DEFAULT_PORT)
        self.assertEqual(config_store.parse_port(True), config_store.DEFAULT_PORT)

    def test_load_corrupt_json_strict_raises_and_keeps_file(self):
        self.path.write_text("{not valid json", encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(config_store.ConfigError) as ctx:
            config_store.load_config(self.path, strict=True)
        self.assertEqual(ctx.exception.code, "CONFIG_INVALID")
        self.assertEqual(self.path.read_bytes(), before)

    def test_load_corrupt_json_non_strict_reports_error(self):
        self.path.write_text("[]", encoding="utf-8")
        cfg = config_store.load_config(self.path, strict=False)
        self.assertIn("load_error", cfg)
        self.assertEqual(cfg["default_quality"], "auto")

    def test_load_non_object_strict_raises(self):
        self.path.write_text("[1,2]", encoding="utf-8")
        with self.assertRaises(config_store.ConfigError):
            config_store.load_config(self.path, strict=True)

    def test_load_permission_error_strict(self):
        self.path.write_text('{"out_dir":"x"}', encoding="utf-8")
        orig = Path.read_text

        def boom(self_, *a, **k):
            raise PermissionError("locked by another process")

        Path.read_text = boom
        try:
            with self.assertRaises(config_store.ConfigError) as ctx:
                config_store.load_config(self.path, strict=True)
            self.assertEqual(ctx.exception.code, "CONFIG_UNREADABLE")
        finally:
            Path.read_text = orig

    def test_load_port_string_is_tolerated(self):
        self.path.write_text(json.dumps({"out_dir": "D:\\x", "port": "8766"}), encoding="utf-8")
        cfg = config_store.load_config(self.path)
        self.assertEqual(cfg["port"], 8766)

    def test_merge_save_preserves_unknown_keys_and_assistant(self):
        self.path.write_text(json.dumps({
            "out_dir": "D:\\old", "port": 8766, "custom_key": "keep-me",
            "assistant": {"api_key": "secret-k", "base_url": "http://127.0.0.1:3425/v1", "model": "m"},
        }), encoding="utf-8")
        cfg = config_store.merge_save(self.path, {"out_dir": "D:\\new", "default_quality": "mp3_320"}, lock=self.lock)
        self.assertEqual(cfg["out_dir"], "D:\\new")
        self.assertEqual(cfg["default_quality"], "mp3_320")
        disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(disk["custom_key"], "keep-me")
        self.assertEqual(disk["assistant"]["api_key"], "secret-k")
        self.assertEqual(disk["port"], 8766)
        self.assertEqual(disk["default_quality"], "mp3_320")
        self.assertFalse((self.tmp / "config.json.tmp").exists())

    def test_merge_save_never_overwrites_corrupt_config(self):
        self.path.write_text("{broken", encoding="utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(config_store.ConfigError) as ctx:
            config_store.merge_save(self.path, {"out_dir": "D:\\new"}, lock=self.lock)
        self.assertIn(ctx.exception.code, ("CONFIG_INVALID", "CONFIG_UNREADABLE"))
        self.assertEqual(self.path.read_bytes(), before)

    def test_merge_save_verify_failure_reported(self):
        # 模拟写后读回不一致（读取被替换成返回旧值）
        orig_read = Path.read_text
        calls = {"n": 0}

        def fake_read(self_, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise FileNotFoundError()
            return '{"out_dir":"D:\\\\other","port":8766,"default_quality":"auto"}'

        Path.read_text = fake_read
        try:
            with self.assertRaises(config_store.ConfigError) as ctx:
                config_store.merge_save(self.path, {"out_dir": "D:\\new"}, lock=self.lock)
            self.assertEqual(ctx.exception.code, "CONFIG_VERIFY_FAILED")
        finally:
            Path.read_text = orig_read

    def test_merge_save_write_failure_reports(self):
        orig_replace = config_store.os.replace

        def boom(*a, **k):
            raise OSError("disk full")

        config_store.os.replace = boom
        try:
            with self.assertRaises(config_store.ConfigError) as ctx:
                config_store.merge_save(self.path, {"out_dir": "D:\\new"}, lock=self.lock)
            self.assertEqual(ctx.exception.code, "CONFIG_WRITE_FAILED")
        finally:
            config_store.os.replace = orig_replace

    def test_public_config_never_exposes_assistant(self):
        pub = config_store.public_config({
            "out_dir": "D:\\x", "port": 8766, "default_quality": "flac",
            "assistant": {"api_key": "secret"},
        })
        self.assertEqual(set(pub.keys()), {"out_dir", "port", "default_quality"})
        self.assertNotIn("secret", json.dumps(pub))
        pub2 = config_store.public_config({"out_dir": "x", "port": 1, "load_error": "bad"})
        self.assertIn("load_error", pub2)


class ServerConfigApiTests(unittest.TestCase):
    """用隔离的临时 CONFIG_PATH 起一个真实 HTTP 服务，验证 GET/POST /api/config 与任务默认质量。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="imd_cfgapi_"))
        cls.cfg_path = cls.tmp / "config.json"
        cls.cfg_path.write_text(json.dumps({
            "out_dir": str(cls.tmp / "music"), "port": 0,
            "assistant": {"api_key": "k-secret", "base_url": "http://127.0.0.1:1/v1", "model": "m"},
            "custom_top": {"keep": True},
        }), encoding="utf-8")
        cls._orig_cfg = server.CONFIG_PATH
        server.CONFIG_PATH = cls.cfg_path
        cls.srv = server.LocalServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.shutdown()
            cls.srv.server_close()
        finally:
            server.CONFIG_PATH = cls._orig_cfg

    def req(self, method, path, body=None):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw.decode("utf-8")), raw
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                d = json.loads(raw.decode("utf-8"))
            except Exception:
                d = {}
            return e.code, d, raw

    def test_01_get_config_shape(self):
        st, d, raw = self.req("GET", "/api/config")
        self.assertEqual(st, 200, raw)
        self.assertEqual(set(d["config"].keys()), {"out_dir", "port", "default_quality"})
        self.assertEqual(d["config"]["default_quality"], "auto")
        self.assertNotIn("assistant", d["config"])
        self.assertNotIn("k-secret", raw.decode("utf-8"))

    def test_02_post_default_quality_only_keeps_dir_and_unknown_keys(self):
        st, d, raw = self.req("POST", "/api/config", {"default_quality": "flac"})
        self.assertEqual(st, 200, raw)
        self.assertEqual(d["config"]["default_quality"], "flac")
        disk = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(disk["default_quality"], "flac")
        self.assertEqual(disk["out_dir"], str(self.tmp / "music"))
        self.assertEqual(disk["custom_top"], {"keep": True})
        self.assertEqual(disk["assistant"]["api_key"], "k-secret")

    def test_03_post_invalid_quality_rejected(self):
        st, d, _ = self.req("POST", "/api/config", {"default_quality": "lossless_999"})
        self.assertEqual(st, 400)
        self.assertFalse(d.get("ok"))
        self.assertEqual(json.loads(self.cfg_path.read_text(encoding="utf-8"))["default_quality"], "flac")

    def test_04_post_out_dir_and_quality_together(self):
        new_dir = str(self.tmp / "new_music")
        st, d, raw = self.req("POST", "/api/config", {"out_dir": new_dir, "default_quality": "mp3_320"})
        self.assertEqual(st, 200, raw)
        self.assertEqual(d["config"]["out_dir"], new_dir)
        self.assertEqual(d["config"]["default_quality"], "mp3_320")
        self.assertTrue(Path(new_dir).is_dir())
        disk = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(disk["out_dir"], new_dir)
        self.assertEqual(disk["default_quality"], "mp3_320")

    def test_05_post_empty_or_none_rejected(self):
        st, d, _ = self.req("POST", "/api/config", {})
        self.assertEqual(st, 400)
        st, d, _ = self.req("POST", "/api/config", {"out_dir": ""})
        self.assertEqual(st, 400)
        self.assertIn("不能为空", d.get("error", ""))

    def test_06_corrupt_config_get_returns_defaults_with_error_and_post_refuses(self):
        # 模拟配置文件损坏（保存原字节，结束后恢复）
        good = self.cfg_path.read_bytes()
        try:
            self.cfg_path.write_text("{broken json", encoding="utf-8")
            st, d, raw = self.req("GET", "/api/config")
            self.assertEqual(st, 200)
            self.assertEqual(d["config"]["default_quality"], "auto")
            self.assertTrue(d.get("config_error") or d["config"].get("load_error"))
            self.assertIn("损坏", d.get("config_error", "") + d["config"].get("load_error", ""))
            # POST 不得覆盖损坏文件
            st, d, _ = self.req("POST", "/api/config", {"default_quality": "flac"})
            self.assertEqual(st, 500)
            self.assertEqual(d.get("code"), "CONFIG_INVALID")
            self.assertEqual(self.cfg_path.read_text(encoding="utf-8"), "{broken json")
        finally:
            self.cfg_path.write_bytes(good)

    def test_07_default_quality_used_by_job_when_omitted(self):
        # 直接调用 _default_quality / 验证 _post_job 缺省取值逻辑（不真实起下载）
        self.req("POST", "/api/config", {"default_quality": "mp3_128"})
        self.assertEqual(server._default_quality(), "mp3_128")
        # 显式传 quality 优先：用一个不存在 rid 的任务验证 Job 构造阶段拿到的是显式值
        captured = {}

        class FakeJob:
            def __init__(self, album, tracks, quality="auto", lyric=True, overwrite=False, out_root=None, kind="songs"):
                captured.update(quality=quality, lyric=lyric, overwrite=overwrite, kind=kind)
                self.id = "fakejob"; self.title = "t"; self.kind = kind; self.out_dir = "x"
                self.status = "running"; self.created = 0

            def start(self):
                pass

            def snapshot(self):
                return {"id": "fakejob", "kind": self.kind, "title": "t", "status": "queued", "total": 1, "quality": captured.get("quality")}

        orig = server.Job
        server.Job = FakeJob
        try:
            st, d, raw = self.req("POST", "/api/job", {"kind": "song", "song": {"rid": "1", "name": "t", "artist": "a"}})
            self.assertEqual(st, 200, raw)
            self.assertEqual(captured.get("quality"), "mp3_128")
            captured.clear()
            server.JOBS.clear()
            st, d, raw = self.req("POST", "/api/job", {"kind": "song", "quality": "flac", "song": {"rid": "1", "name": "t", "artist": "a"}})
            self.assertEqual(st, 200, raw)
            self.assertEqual(captured.get("quality"), "flac")
        finally:
            server.Job = orig
            server.JOBS.clear()


if __name__ == "__main__":
    unittest.main()
