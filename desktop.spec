# -*- mode: python ; coding: utf-8 -*-
"""Infinity Music Downloader — PyInstaller onefile 打包配置（2026-12-27，UI v2 落地）。

用法（仓库根目录）：
    python -m PyInstaller --noconfirm --clean desktop.spec

要点：
- 入口 desktop/server.py（--desktop 内置 pywebview + WebView2 外壳，缺失时回退浏览器）；
- web 资产按相对路径映射进包内 sys._MEIPASS：web/index.html、web/vendor/、web/mascot/、web/ui-v2/；
- 绝不打入 config.json（可能含 assistant.api_key）、playlists.json（运行期数据）、cover_cache、_private；
- 冻结态运行期数据（config/logs/playlists/cover_cache）由 server.py 写到 %APPDATA%/InfinityMusicDownloader。
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules  # noqa: E402

SRC = Path(SPECPATH).resolve() / "desktop"  # noqa: F821  (PyInstaller 注入 SPECPATH)

datas = [
    (str(SRC / "web" / "index.html"), "web"),
    (str(SRC / "web" / "vendor"), "web/vendor"),
    (str(SRC / "web" / "mascot"), "web/mascot"),
    (str(SRC / "web" / "ui-v2"), "web/ui-v2"),
    (str(SRC / "icon_app_A.ico"), "."),
]

# launcher 由 server.py main() 内延迟导入；pywebview 平台后端是动态导入，PyInstaller 静态分析看不到。
hiddenimports = [
    "playlists",
    "covers",
    "launcher",
    "webview.platforms.winforms",
    "webview.platforms.win32",
    "webview.platforms.edgechromium",
    "webview.platforms.mshtml",
] + collect_submodules("webview.dom")

a = Analysis(  # noqa: F821
    [str(SRC / "server.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pytest", "pydoc", "doctest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="InfinityMusicDownloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    # 本机火绒会拦截未签名新 exe 在系统 TEMP（E:\Temp / %LOCALAPPDATA%\Temp）里建 _MEI 目录
    # （PyInstaller 6.22.3 默认 onefile 连 hello 都报 Could not create temporary directory!）。
    # 解压到“当前工作目录”（双击 exe 时即 exe 所在目录）可正常通过；便携包解压后双击即可。
    runtime_tmpdir=".",
    icon=str(SRC / "icon_app_A.ico"),
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
