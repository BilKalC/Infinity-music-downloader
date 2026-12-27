#!/usr/bin/env python3
"""UI v2（设计落地）静态与静态服务测试。

覆盖：
- desktop/web/ui-v2 资产齐全（tokens / glass / fluid / ui-v2.css/js / 图标 42 / 壁纸 / 徽章）
- index.html 的接入顺序（vendor tokens → 旧 style → tokens → glass → ui-v2.css）
- /ui-v2/<rel> 只读静态路由（MIME、404、防穿越）与 /mascot/renderer_art.js 可 GET
- 看板娘 art 渲染器（契约 v1.3 §13）与安装清单（APP_FILES / APP_DIRS）
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
WEB = DESKTOP / "web"
UI = WEB / "ui-v2"
sys.path.insert(0, str(DESKTOP))

import server  # noqa: E402


class UiV2StaticTests(unittest.TestCase):
    def test_assets_present(self):
        for rel in (
            "tokens.css", "glass.css", "fluid.js", "ui-v2.css", "ui-v2.js",
            "vendor/liquid-glass/tokens.css", "vendor/liquid-glass/refraction.js", "vendor/liquid-glass/LICENSE",
            "assets/wallpapers/wall_window_16x9.png", "assets/wallpapers/wall_window_9x16.png",
            "assets/wallpapers/wall_rooftop_16x9.png", "assets/wallpapers/wall_rooftop_9x16.png",
            "assets/wallpapers/wall_face_1x1.png",
            "assets/mascot_stage.png", "assets/empty_state_neutral.png",
            "assets/badge/badge_idle_face_108.png", "assets/badge/badge_downloading_face_108.png",
            "assets/badge/badge_done_face_108.png", "assets/badge/badge_fail_face_108.png",
            "assets/app/icon_app_A.svg",
            "assets/app/icon_app_A.ico",
            "assets/app/icon_app_A_256.png",
        ):
            self.assertTrue((UI / rel).is_file(), rel)
        self.assertEqual(len(list((UI / "icons").glob("*.svg"))), 42)
        self.assertFalse((WEB / "assets").exists(), "desktop/web/assets must stay absent")

    def test_index_wiring_order(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="zh-CN" data-theme="dark" data-glass="standard" data-flow="on">', html)
        i_vendor = html.index("ui-v2/vendor/liquid-glass/tokens.css")
        i_style = html.index("<style>")
        i_tokens = html.index('href="ui-v2/tokens.css"')
        i_glass = html.index('href="ui-v2/glass.css"')
        i_css = html.index('href="ui-v2/ui-v2.css"')
        self.assertLess(i_vendor, i_style)
        self.assertLess(i_style, i_tokens)
        self.assertLess(i_tokens, i_glass)
        self.assertLess(i_glass, i_css)
        for rel in ("ui-v2/vendor/liquid-glass/refraction.js", "ui-v2/fluid.js", "ui-v2/ui-v2.js"):
            self.assertIn(rel, html)
        self.assertIn('class="app ui-v2"', html)
        self.assertIn('id="uiFluid"', html)
        self.assertIn('id="uiWallWide"', html)
        self.assertIn('id="uiWallNarrow"', html)
        for needle in ('id="uiSidebar"', 'id="btnWallpaper"', 'id="btnSettings"', 'id="wallpaperMask"', 'id="settingsMask"'):
            self.assertIn(needle, html)
        # 原有业务 ID 必须保留（v2 只增加外壳）
        for needle in ('id="btnLibrary"', 'id="btnPlaylists"', 'id="btnJobs"', 'id="btnAssistant"',
                       'id="songInput"', 'id="libList"', 'id="playerAudio"', 'id="jobPanel"',
                       'id="assistantPanel"', 'id="playlistsMask"'):
            self.assertIn(needle, html)
        # 无外部静态资源 / 无 CDN
        for m in re.finditer(r'<(?:script|link)[^>]*\b(?:src|href)=["\']([^"\']+)["\']', html, re.I):
            self.assertNotRegex(m.group(1), r"^(?:https?:)?//")

    def test_ui_js_and_css_have_no_external_fetches(self):
        for name in ("ui-v2.css", "ui-v2.js", "fluid.js", "glass.css", "tokens.css"):
            text = (UI / name).read_text(encoding="utf-8")
            for m in re.finditer(r"(?:https?:)?//[a-z0-9.\-]+\.[a-z]{2,}", text, re.I):
                self.assertIn(m.group(0), ("http://www.w3.org/2000/svg",), f"{name}: {m.group(0)}")
            self.assertNotIn("@import", text, name)

    def test_renderer_art_contract(self):
        text = (WEB / "mascot" / "renderer_art.js").read_text(encoding="utf-8")
        self.assertIn("id: 'art'", text)
        self.assertIn("registerRenderer", text)
        self.assertIn("ui-v2/assets/mascot_stage.png", text)
        for bad in ("<canvas", "live2d", "pixi", "cubism", "requestAnimationFrame", "setTimeout", "setInterval", "fetch("):
            self.assertNotIn(bad, text)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        ctx = html.index('src="mascot/renderer_art.js"')
        self.assertGreater(ctx, html.index('src="mascot/renderer_placeholder.js"'))
        self.assertLess(ctx, html.index('<script>\n(function () {'))

    def test_install_and_notices_include_ui_v2(self):
        install = (DESKTOP / "install.py").read_text(encoding="utf-8")
        self.assertIn('web/mascot/renderer_art.js', install)
        self.assertIn('APP_DIRS = ["web/ui-v2"]', install)
        notices = (WEB / "vendor" / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn("liquid-glass", notices)
        self.assertIn("MIT", notices)
        self.assertIn("3D73B1949EE0B20E56A250FF96EF46F9DAC282FBEA082CE65FD6D8ADA00BCA64", notices)
        lic = (UI / "vendor" / "liquid-glass" / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)


class UiV2StaticRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._orig = {"config_path": server.CONFIG_PATH, "playlists_path": server.PLAYLISTS_PATH}
        cls.tmp_root = Path(tempfile.mkdtemp(prefix="imd_ui_v2_"))
        cfg = cls.tmp_root / "config.json"
        cfg.write_text(json.dumps({"out_dir": str(cls.tmp_root / "music"), "port": 0}), encoding="utf-8")
        server.CONFIG_PATH = cfg
        server.PLAYLISTS_PATH = cls.tmp_root / "playlists.json"
        cls.httpd = server.LocalServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"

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
        shutil.rmtree(cls.tmp_root, ignore_errors=True)

    def _get(self, path: str):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()

    def test_serves_css_js_svg_png(self):
        for path, ctype, size in (
            ("/ui-v2/tokens.css", "text/css", None),
            ("/ui-v2/ui-v2.css", "text/css", None),
            ("/ui-v2/ui-v2.js", "javascript", None),
            ("/ui-v2/vendor/liquid-glass/refraction.js", "javascript", None),
            ("/ui-v2/icons/search.svg", "image/svg+xml", None),
            ("/ui-v2/assets/wallpapers/wall_window_16x9.png", "image/png", None),
            ("/ui-v2/assets/badge/badge_idle_face_108.png", "image/png", None),
        ):
            status, ct, body = self._get(path)
            self.assertEqual(status, 200, path)
            self.assertIn(ctype, ct, path)
            self.assertGreater(len(body), 100, path)

    def test_serves_app_icon_ico_and_favicon(self):
        # 应用图标 .ico 可通过 /ui-v2 路由读取，/favicon.ico 返回真实 ico（不再 204 空白）
        status, ct, body = self._get("/ui-v2/assets/app/icon_app_A.ico")
        self.assertEqual(status, 200)
        self.assertIn("image/x-icon", ct)
        self.assertEqual(body[:4], b"\x00\x00\x01\x00")
        status, ct, body = self._get("/favicon.ico")
        self.assertEqual(status, 200)
        self.assertIn("image/x-icon", ct)
        self.assertEqual(body[:4], b"\x00\x00\x01\x00")

    def test_serves_mascot_renderer_art(self):
        status, ct, body = self._get("/mascot/renderer_art.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", ct)
        self.assertIn(b"id: 'art'", body)

    def test_rejects_traversal_unknown_type_and_missing(self):
        for path in ("/ui-v2/../server.py", "/ui-v2/%2e%2e/server.py", "/ui-v2/nope.css", "/ui-v2/server.py"):
            status, _ct, _body = self._get(path)
            self.assertIn(status, (400, 404), path)
        with self.assertRaises(server.PlayerPathError):
            server._resolve_ui_v2_file("../server.py")
        fp, ct = server._resolve_ui_v2_file("ui-v2.css")
        self.assertTrue(fp.endswith("ui-v2.css"))
        self.assertIn("text/css", ct)


if __name__ == "__main__":
    unittest.main()
