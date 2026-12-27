#!/usr/bin/env python3
"""安装 / 更新 Infinity Music Downloader（无限音乐下载器）到本机，并创建桌面快捷方式、注册 MCP 到 WorkBuddy。

用法：
  python install.py                 # 安装到默认目录（F:\\Apps\\InfinityMusicDownloader，依次回退 E/D/用户目录）
  python install.py --target "D:\\Tools\\InfinityMusicDownloader"
  python install.py --no-mcp --no-shortcut --no-launch
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent
APP_FILES = [
    "kuwo.py", "kuwo_des.py", "server.py", "config_store.py", "playlists.py", "covers.py", "launcher.py", "agent_client.py", "kwdl.py", "mcp_server.py",
    "web/index.html",
    "web/vendor/lrc-file-parser/lrc-file-parser.min.js", "web/vendor/lrc-file-parser/LICENSE",
    "web/vendor/deep-chat/deepChat.bundle.js", "web/vendor/deep-chat/LICENSE", "web/vendor/deep-chat/README.md",
    "web/mascot/mascot_bus.js", "web/mascot/renderer_placeholder.js", "web/mascot/renderer_art.js",
    "web/vendor/THIRD_PARTY_NOTICES.md",
    "启动.bat", "安装.bat", "卸载.bat", "install.py", "uninstall.py",
    "README.md", "AGENT.md",
    "icon_app_A.ico",  # A2 应用图标（快捷方式 IconLocation 指向安装目录下的该文件）
]
# UI v2 设计资产整目录随安装（tokens / glass / 图标 / 壁纸 / 徽章 / vendor liquid-glass）
APP_DIRS = ["web/ui-v2"]
# 供快捷方式/窗口标题栏使用的应用图标（由 design/mascot/05_icon/app/icon_app_A_1024.png 生成的多尺寸 ico）
APP_ICON = "icon_app_A.ico"
SHORTCUT_NAME = "Infinity Music Downloader.lnk"
MCP_KEY = "kuwo-downloader"


def default_target() -> Path:
    home = Path.home()
    for root in ("F:\\", "E:\\", "D:\\"):
        if os.path.isdir(root):
            cand = Path(root) / "Apps" / "InfinityMusicDownloader"
            try:
                cand.mkdir(parents=True, exist_ok=True)
                return cand
            except OSError:
                continue
    return home / "Apps" / "InfinityMusicDownloader"


def python_exes() -> tuple[str, str]:
    """Return (python.exe, pythonw.exe) paths suitable for shortcuts/MCP."""
    exe = Path(sys.executable)
    py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    pyw = py.with_name("pythonw.exe")
    return str(py), (str(pyw) if pyw.exists() else str(py))


def copy_app(target: Path) -> None:
    if target.resolve() == SRC:
        print("[1/4] 源目录即目标目录，跳过复制")
        return
    target.mkdir(parents=True, exist_ok=True)
    for rel in APP_FILES:
        s = SRC / rel
        if not s.exists():
            print(f"  ! 缺少文件，跳过：{rel}")
            continue
        d = target / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
    for rel in APP_DIRS:
        s = SRC / rel
        if not s.is_dir():
            print(f"  ! 缺少目录，跳过：{rel}")
            continue
        shutil.copytree(s, target / rel, dirs_exist_ok=True)
    print(f"[1/4] 已复制程序文件 → {target}")


def create_shortcuts(target: Path, pyw: str) -> list[str]:
    ps = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$targets = @(
  (Join-Path ([Environment]::GetFolderPath('Desktop')) '__NAME__'),
  (Join-Path ([Environment]::GetFolderPath('Programs')) '__NAME__')
)
$made = @()
foreach ($p in $targets) {
  $dir = Split-Path -Parent $p
  if (-not (Test-Path $dir)) { continue }
  $lnk = $ws.CreateShortcut($p)
  $lnk.TargetPath = '__PYW__'
  $lnk.Arguments = '"__SERVER__" --desktop'
  $lnk.WorkingDirectory = '__TARGET__'
  $lnk.Description = 'Infinity Music Downloader · 无限音乐下载器（本地音乐下载与歌词搜索）'
  $lnk.IconLocation = '__ICON__'
  $lnk.Save()
  $made += $p
}
$made | ForEach-Object { Write-Output $_ }
"""
    ps = (ps.replace("__NAME__", SHORTCUT_NAME)
            .replace("__PYW__", pyw.replace("'", "''"))
            .replace("__SERVER__", str(target / "server.py").replace("'", "''"))
            .replace("__TARGET__", str(target).replace("'", "''"))
            .replace("__ICON__", (str(target / "icon_app_A.ico") if (target / "icon_app_A.ico").is_file() else pyw + ",0").replace("'", "''")))
    tmp = target / "logs" / "_mk_shortcut.ps1"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(ps, encoding="utf-8-sig")
    made: list[str] = []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if out.returncode != 0:
            print("  ! 创建快捷方式失败：", (out.stderr or out.stdout).strip()[:300])
        else:
            made = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    except Exception as e:  # noqa: BLE001
        print("  ! 创建快捷方式异常：", e)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    if made:
        print("[2/4] 已创建快捷方式：")
        for m in made:
            print("      " + m)
    else:
        print("[2/4] 未创建快捷方式")
    return made


def register_mcp(target: Path, py: str) -> bool:
    mcp_path = Path.home() / ".workbuddy" / "mcp.json"
    entry = {
        "type": "stdio",
        "command": py,
        "args": [str(target / "mcp_server.py")],
        "env": {},
        "description": "Infinity Music Downloader（无限音乐下载器）：单曲/专辑/歌词搜歌与下载、任务队列管理（本地服务 127.0.0.1）。WorkBuddy 新会话或在连接器页信任后可用。",
    }
    data: dict = {"mcpServers": {}}
    if mcp_path.exists():
        try:
            raw = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                data = raw
        except Exception as e:  # noqa: BLE001
            print(f"  ! 现有 mcp.json 解析失败，已跳过 MCP 注册：{e}")
            return False
        bdir = target / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        bak = bdir / f"mcp.json.{time.strftime('%Y%m%d-%H%M%S')}.bak"
        shutil.copy2(mcp_path, bak)
        print(f"      已备份原 mcp.json → {bak}")
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    servers[MCP_KEY] = entry
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = mcp_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, mcp_path)
    print(f"[3/4] 已向 {mcp_path} 注册 MCP 服务「{MCP_KEY}」")
    return True


def launch(target: Path, pyw: str) -> None:
    try:
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW (GUI window still shows)
        subprocess.Popen([pyw, str(target / "server.py"), "--desktop"], cwd=str(target),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, **kwargs)
        print("[4/4] 已启动本地服务并打开界面")
    except Exception as e:  # noqa: BLE001
        print("  ! 启动失败，请双击桌面快捷方式：", e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="安装 Infinity Music Downloader（无限音乐下载器）")
    ap.add_argument("--target", default=None, help="安装目录（默认 F:\\Apps\\InfinityMusicDownloader）")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--no-mcp", action="store_true", help="不注册 MCP 到 WorkBuddy")
    ap.add_argument("--no-launch", action="store_true")
    args = ap.parse_args(argv)

    target = Path(args.target).expanduser().resolve() if args.target else default_target()
    py, pyw = python_exes()
    print("=" * 62)
    print(" Infinity Music Downloader · 无限音乐下载器 · 安装")
    print("=" * 62)
    print("安装目录 :", target)
    print("Python   :", py)
    copy_app(target)
    try:
        (target / "pythonw_path.txt").write_text(pyw, encoding="utf-8")
    except OSError:
        pass

    made: list[str] = []
    if not args.no_shortcut:
        made = create_shortcuts(target, pyw)
        if os.name == "nt":
            try:
                # force Explorer to refresh icon cache / show new shortcut immediately
                subprocess.Popen(["ie4uinit.exe", "-show"], creationflags=0x08000000,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:  # noqa: BLE001
                pass
    else:
        print("[2/4] 跳过快捷方式")

    if not args.no_mcp:
        register_mcp(target, py)
    else:
        print("[3/4] 跳过 MCP 注册")

    info = {
        "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "install_dir": str(target),
        "python": py, "pythonw": pyw,
        "shortcuts": made,
        "mcp_key": None if args.no_mcp else MCP_KEY,
        "version": "1.0.0",
    }
    (target / "install_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.no_launch:
        print("[4/4] 跳过启动；可双击桌面「Infinity Music Downloader」")
    else:
        launch(target, pyw)

    print("-" * 62)
    print(" 完成。双击桌面「Infinity Music Downloader」即可使用；")
    print(" 卸载：运行安装目录下的「卸载.bat」或桌面快捷方式删除后删除安装目录。")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())
