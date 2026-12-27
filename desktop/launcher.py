#!/usr/bin/env python3
"""A 方案桌面窗口外壳：用 pywebview + WebView2 承载本地网页，无浏览器地址栏。

- 仅在 Windows 且有 WebView2 Runtime 时使用独立窗口；
- pywebview 缺失 / WebView2 缺失 / 启动失败时自动回退默认浏览器；
- 必须在主线程调用 launch_desktop()，以便 WinForms / COM 正常初始化。
"""
from __future__ import annotations

import logging
import sys
import webbrowser

LOG = logging.getLogger("imd.launcher")
APP_TITLE = "Infinity Music Downloader · 无限音乐下载器"
WINDOW_WIDTH = 1200
WINDOW_HEIGHT = 820


def _webview2_present() -> bool:
    """检查 Evergreen WebView2 Runtime 是否已安装（与 pywebview 判断一致）。"""
    if sys.platform != "win32":
        return False
    try:
        import winreg  # noqa: PLC0415

        clsid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        keys = [
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{clsid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{clsid}"),
            (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{clsid}"),
        ]
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path):
                    return True
            except OSError:
                continue
    except Exception as exc:  # noqa: BLE001
        LOG.debug("WebView2 registry check failed: %s", exc)
    return False


def can_use_desktop_window() -> tuple[bool, str]:
    """返回 (是否可用, 不可用原因)。"""
    if sys.platform != "win32":
        return False, "非 Windows 平台"
    try:
        import webview  # noqa: F401, PLC0415
    except Exception as exc:  # noqa: BLE001
        return False, f"pywebview 不可用: {exc}"
    if not _webview2_present():
        try:
            import webview
            if webview.settings.get("WEBVIEW2_RUNTIME_PATH"):
                return True, ""
        except Exception:  # noqa: BLE001
            pass
        return False, "未安装 WebView2 Runtime"
    return True, ""


def open_browser(url: str) -> None:
    LOG.info("fallback to default browser: %s", url)
    webbrowser.open(url)


def app_icon_path() -> str | None:
    """应用图标（多尺寸 ico）的绝对路径：冻结态在 _MEIPASS，安装/源码态在 desktop/ 或 backend 同目录。"""
    from pathlib import Path  # noqa: PLC0415

    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "icon_app_A.ico")
        candidates.append(Path(meipass) / "web" / "ui-v2" / "assets" / "app" / "icon_app_A.ico")
    here = Path(__file__).resolve().parent
    candidates.append(here / "icon_app_A.ico")
    candidates.append(here / "web" / "ui-v2" / "assets" / "app" / "icon_app_A.ico")
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def launch_desktop(url: str, on_closed=None, width: int = WINDOW_WIDTH,
                   height: int = WINDOW_HEIGHT) -> int:
    """启动独立桌面窗口；不可用时回退浏览器。返回进程退出码。"""
    ok, reason = can_use_desktop_window()
    if not ok:
        LOG.warning("desktop window unavailable (%s); %s", reason, url)
        open_browser(url)
        return 0

    try:
        import webview  # noqa: PLC0415

        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        # pywebview 的窗口图标只能通过 start(icon=...) 设置（settings/start 写入 _state['icon']）
        icon = app_icon_path()
        window = webview.create_window(
            title=APP_TITLE,
            url=url,
            width=width,
            height=height,
            min_size=(900, 620),
            resizable=True,
            background_color="#0f1117",
            text_select=True,
        )
        if on_closed is not None:
            window.events.closing += on_closed
        # 让 server._graceful_shutdown() 能在 /api/shutdown 后关闭本窗口（进程随之退出）
        # 注意：server.py 以 __main__ 运行时，`import server` 会得到**第二份**模块（其 _SHUTDOWN_HOOK 等均为空），
        # 所以必须回填到 __main__（若存在）或 server。
        try:
            import sys as _sys  # noqa: PLC0415
            target = _sys.modules.get("__main__")
            if target is None or not hasattr(target, "_WINDOW_REF"):
                import server as target  # noqa: PLC0415
            target._WINDOW_REF = window
        except Exception:  # noqa: BLE001
            pass
        LOG.info("desktop window started: %s", url)
        try:
            webview.start(icon=icon) if icon else webview.start()
        except TypeError:
            webview.start()
        return 0
    except Exception as exc:  # noqa: BLE001
        LOG.exception("desktop window failed (%s), fallback to browser", exc)
        open_browser(url)
        return 0
