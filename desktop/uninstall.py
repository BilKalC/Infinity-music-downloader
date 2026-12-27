#!/usr/bin/env python3
"""卸载 Infinity Music Downloader（无限音乐下载器）：删除快捷方式、取消 MCP 注册、关闭服务并删除安装目录。"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SHORTCUT_NAME = "Infinity Music Downloader.lnk"
MCP_KEY = "kuwo-downloader"


def remove_shortcuts() -> None:
    ps = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$paths = @(
  (Join-Path ([Environment]::GetFolderPath('Desktop')) '__NAME__'),
  (Join-Path ([Environment]::GetFolderPath('Programs')) '__NAME__')
)
foreach ($p in $paths) {
  if (Test-Path $p) { Remove-Item $p -Force; Write-Output ("removed: " + $p) }
}
"""
    ps = ps.replace("__NAME__", SHORTCUT_NAME)
    t = Path(tempfile.gettempdir()) / "_imd_uninstall.ps1"
    t.write_text(ps, encoding="utf-8-sig")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(t)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for ln in out.stdout.splitlines():
            if ln.strip():
                print(" ", ln.strip())
    except Exception as e:  # noqa: BLE001
        print("  ! 删除快捷方式失败：", e)
    finally:
        try:
            t.unlink()
        except OSError:
            pass


def stop_service() -> None:
    try:
        cfg = json.loads((APP_DIR / "config.json").read_text(encoding="utf-8"))
        port = int(cfg.get("port") or 8765)
    except Exception:  # noqa: BLE001
        port = 8765
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b"{}",
                                     headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2).read()
        print("  已关闭本地服务")
        time.sleep(0.8)
    except Exception:  # noqa: BLE001
        pass


def unregister_mcp() -> None:
    mcp_path = Path.home() / ".workbuddy" / "mcp.json"
    if not mcp_path.exists():
        return
    try:
        data = json.loads(mcp_path.read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        print("  ! 读取 mcp.json 失败，跳过：", e)
        return
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if isinstance(servers, dict) and MCP_KEY in servers:
        bdir = APP_DIR / "backups"
        bdir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(mcp_path, bdir / f"mcp.json.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        servers.pop(MCP_KEY, None)
        tmp = mcp_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, mcp_path)
        print(f"  已从 {mcp_path} 移除 MCP 服务「{MCP_KEY}」")


def remove_app_dir() -> None:
    os.chdir(tempfile.gettempdir())
    for _ in range(8):
        try:
            shutil.rmtree(APP_DIR)
            print(f"  已删除安装目录：{APP_DIR}")
            return
        except FileNotFoundError:
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    print(f"  ! 无法完全删除 {APP_DIR}，请手动删除该文件夹")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-y", "--yes", action="store_true", help="不询问直接卸载")
    args = ap.parse_args(argv)
    print("=" * 56)
    print(" 卸载 Infinity Music Downloader（无限音乐下载器）")
    print(" 安装目录 :", APP_DIR)
    print(" 注意：下载好的音乐文件（默认在 E:\\Music\\InfinityMusicDownloader）不会被删除。")
    print("=" * 56)
    if not args.yes:
        try:
            ans = input("确认卸载？输入 y 回车继续：").strip().lower()
        except EOFError:
            ans = ""
        if ans not in ("y", "yes"):
            print("已取消。")
            return 0
    print("[1/4] 删除快捷方式"); remove_shortcuts()
    print("[2/4] 关闭本地服务"); stop_service()
    print("[3/4] 取消 MCP 注册"); unregister_mcp()
    print("[4/4] 删除安装目录"); remove_app_dir()
    print("卸载完成。下载的音乐文件保留在原下载目录。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
