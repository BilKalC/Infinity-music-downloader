# -*- mode: python ; coding: utf-8 -*-
r"""Infinity Music Downloader 1.0.0 一键安装/升级程序（Windows onefile）。

用法（仓库根目录）：
    python -m PyInstaller --noconfirm --clean installer\oneclick.spec

产出：installer\dist\InfinityMusicDownloader-Setup-1.0.0.exe
  - 双击：图形界面（tkinter）一键安装/升级到 F:\Apps\InfinityMusicDownloader，停旧服务→备份→复制冻结 exe→快捷方式→启动；可用 --silent 无界面安装。
  - 载荷（payload\）：InfinityMusicDownloader.exe（1.0.0 冻结版）、InfinityMusicDownloader.exe.config、icon_app_A.ico、THIRD_PARTY_NOTICES.md。
"""
from pathlib import Path
ROOT = Path(SPECPATH).resolve()
if not (ROOT / "oneclick.py").is_file():
    ROOT = ROOT.parent

from PyInstaller.utils.hooks import collect_submodules  # noqa: E402

SRC = ROOT  # noqa: F821
PAYLOAD = SRC / "payload"

datas = [
    (str(PAYLOAD / "InfinityMusicDownloader.exe"), "payload"),
    (str(PAYLOAD / "InfinityMusicDownloader.exe.config"), "payload"),
    (str(PAYLOAD / "icon_app_A.ico"), "payload"),
    (str(PAYLOAD / "THIRD_PARTY_NOTICES.md"), "payload"),
]

a = Analysis(  # noqa: F821
    [str(SRC / "oneclick.py")],
    pathex=[str(SRC)],
    binaries=[],
    datas=datas,
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["unittest", "pytest", "pydoc", "doctest"],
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
    name="InfinityMusicDownloader-Setup-1.0.0",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=".",
    icon=str(PAYLOAD / "icon_app_A.ico"),
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
