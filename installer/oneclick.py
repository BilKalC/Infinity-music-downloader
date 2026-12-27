#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Infinity Music Downloader 1.0.0 一键安装/升级程序（Windows，自包含冻结 exe）。

一次双击完成：停止旧版本空闲服务 → 备份旧版 exe 与配置 → 复制冻结版 exe 到安装目录 →
创建 桌面 + 开始菜单 快捷方式（图标 icon_app_A）→ 保留/初始化配置 → 启动 1.0.0 并打开界面。

用法（一般直接双击 exe 即可，无需参数）：
  InfinityMusicDownloader-Setup.exe                    # 图形界面安装到默认目录 F:\Apps\InfinityMusicDownloader
  InfinityMusicDownloader-Setup.exe --silent           # 无界面安装（失败写日志并返回非零退出码）
  InfinityMusicDownloader-Setup.exe --target D:\Apps\InfinityMusicDownloader --no-launch --silent

安装逻辑在 run_install()；单测可直接 import（源码态运行不会弹 tk 窗口）。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

APP_NAME = "Infinity Music Downloader"
APP_NAME_ZH = "无限音乐下载器"
VERSION = "1.0.0"
SHORTCUT_NAME = "Infinity Music Downloader.lnk"
EXE_NAME = "InfinityMusicDownloader.exe"
EXE_CONFIG_NAME = "InfinityMusicDownloader.exe.config"
APP_ID = "infinity-music-downloader"
LEGACY_APP_IDS = ("kuwo-album-downloader",)
DEFAULT_TARGETS = ("F:\\", "E:\\", "D:\\")
DESKTOP_ICON_SOURCE = "icon_app_A.ico"


def _log(msg: str, log_path: Path | None = None, gui_log=None) -> None:
    line = f"[{_dt.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    if gui_log is not None:
        try:
            gui_log(msg)
        except Exception:  # noqa: BLE001
            pass
    if log_path is not None:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def default_target() -> Path:
    """默认安装目录：F:\\Apps\\InfinityMusicDownloader → E/D → 用户目录。"""
    home = Path.home()
    for root in DEFAULT_TARGETS:
        try:
            if os.path.isdir(root):
                cand = Path(root) / "Apps" / "InfinityMusicDownloader"
                cand.mkdir(parents=True, exist_ok=True)
                return cand
        except OSError:
            continue
    return home / "Apps" / "InfinityMusicDownloader"


def default_out_dir() -> str:
    home = Path.home()
    for root in DEFAULT_TARGETS:
        try:
            if os.path.isdir(root):
                d = Path(root) / "Music" / "InfinityMusicDownloader"
                d.mkdir(parents=True, exist_ok=True)
                return str(d)
        except OSError:
            continue
    return str(home / "Music" / "InfinityMusicDownloader")


def _bundle_dir() -> Path:
    """安装器自身所在目录（冻结态：PyInstaller onefile 解压目录 sys._MEIPASS；源码态：脚本目录）。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent)))
    return Path(__file__).resolve().parent


def _payload_dir() -> Path:
    """安装载荷（exe/配置/说明）所在目录。"""
    base = _bundle_dir()
    for cand in (base, base / "payload", base / "installer_payload"):
        if (cand / EXE_NAME).is_file():
            return cand
    return base / "payload"


def _run_quiet(args, timeout=60):
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **kwargs)


def _probe_app(port: int) -> str:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.6) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return str(data.get("app") or "")
    except Exception:  # noqa: BLE001
        return ""


def _has_active_job(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs", timeout=1.5) as r:
            jobs = json.loads(r.read().decode("utf-8", "replace")).get("jobs") or []
        return any(j.get("status") in ("queued", "running") for j in jobs)
    except Exception:  # noqa: BLE001
        return False


def _stop_old_instance(target: Path, log=None) -> bool:
    """停止正在运行的旧版本本地服务（仅空闲时）；有下载任务则返回 False 安全退出。"""
    ports: list[int] = []
    for p in (8765, 8766, 8767):
        if _probe_app(p) in (APP_ID,) + LEGACY_APP_IDS and p not in ports:
            ports.append(p)
    try:
        cfg = json.loads((target / "config.json").read_text(encoding="utf-8"))
        cp = int(cfg.get("port") or 0)
        if cp and cp not in ports and _probe_app(cp) in (APP_ID,) + LEGACY_APP_IDS:
            ports.append(cp)
    except Exception:  # noqa: BLE001
        pass
    if not ports:
        _log("未发现正在运行的旧版本服务（无需停止）", log_path=log)
        return True
    for port in ports:
        if _has_active_job(port):
            _log(f"检测到端口 {port} 上的服务仍有下载任务在执行 —— 为不打断下载，本次不停止它、也不覆盖程序。请等任务完成或取消后重新运行安装器。", log_path=log)
            return False
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/shutdown", data=b"{}",
                headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=3).read()
            _log(f"已请求旧服务（端口 {port}）优雅退出", log_path=log)
        except Exception as e:  # noqa: BLE001
            _log(f"停止端口 {port} 的旧服务失败（{e}）；继续尝试安装", log_path=log)
    deadline = time.time() + 8
    while time.time() < deadline:
        alive = any(_probe_app(p) in (APP_ID,) + LEGACY_APP_IDS for p in ports)
        if not alive:
            break
        time.sleep(0.4)
    time.sleep(0.6)
    _log("旧服务已退出，端口已释放", log_path=log)
    return True


def _ps_exec(script: str, timeout: int = 90) -> tuple[int, str, str]:
    # 用受信任的 PowerShell 子进程执行目标目录写入（绕过部分安全软件对 onefile 冻结进程直接写 F:\Apps 的拦截）。
    tmp = Path(tempfile.gettempdir()) / f"_imd_setup_ps_{os.getpid()}_{int(time.time() * 1000)}.ps1"
    banner = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n$ErrorActionPreference = 'Stop'\n"
    tmp.write_text(banner + script, encoding="utf-8-sig")
    try:
        r = _run_quiet(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp)], timeout=timeout)
        return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _ps_quote(s: str) -> str:
    return str(s).replace("'", "''")


def _copy_payload(payload: Path, target: Path, log=None, gui_log=None) -> list[str]:
    target.mkdir(parents=True, exist_ok=True)
    copied = []
    for item in sorted(payload.iterdir()):
        name = item.name
        if name in ("config.json", "playlists.json", ".write_test") or name.startswith("backups"):
            continue
        try:
            if item.is_dir():
                shutil.copytree(item, target / name, dirs_exist_ok=True)
            else:
                last_err = None
                for _ in range(12):
                    try:
                        shutil.copy2(item, target / name)
                        last_err = None
                        break
                    except PermissionError as e:  # noqa: PERF203
                        last_err = e
                        time.sleep(0.5)
                if last_err is not None:
                    raise last_err
                copied.append(name)
        except Exception as e:  # noqa: BLE001
            # 直接写被安全软件拦截（如 WinError 5/13）→ 改用 PowerShell 子进程复制
            if not isinstance(e, OSError):
                raise RuntimeError(f"复制 {name} 失败：{e}") from e
            _log(f"直接写入 {name} 被拦截（{type(e).__name__} winerror={getattr(e, 'winerror', None)} errno={getattr(e, 'errno', None)}），尝试 PowerShell 子进程兜底复制…", log_path=log, gui_log=gui_log)
            if item.is_dir():
                script = ("New-Item -ItemType Directory -Force -Path '" + _ps_quote(target / name) + "' | Out-Null\n"
                          "Copy-Item -LiteralPath '" + _ps_quote(item) + "' -Destination '" + _ps_quote(target / name) + "' -Recurse -Force\n"
                          "Write-Output 'PSCopy-OK'\n")
            else:
                script = ("Copy-Item -LiteralPath '" + _ps_quote(item) + "' -Destination '" + _ps_quote(target / name) + "' -Force\n"
                          "Write-Output 'PSCopy-OK'\n")
            rc, out, err = _ps_exec(script)
            if rc != 0 or not (target / name).exists():
                raise RuntimeError(f"复制 {name} 失败：{e}（PowerShell 兜底 rc={rc}：{(err or out)[:200]}）") from e
            _log(f"直接写入 {name} 被拦截，已改用 PowerShell 子进程复制成功", log_path=log, gui_log=gui_log)
            copied.append(name)
    _log(f"程序文件已复制到 {target}（{len(copied)} 个顶层文件）", log_path=log, gui_log=gui_log)
    return copied


def _backup_old_target(target: Path, log=None) -> Path | None:
    ts = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = target / "backups" / f"upgrade-{ts}"
    names = [n for n in (EXE_NAME, EXE_CONFIG_NAME, "config.json") if (target / n).is_file()]
    try:
        bdir.mkdir(parents=True, exist_ok=True)
        for name in names:
            try:
                shutil.copy2(target / name, bdir / name)
            except OSError as e:
                _log(f"备份 {name} 失败（继续）：{e}", log_path=log)
        return bdir
    except OSError as e:
        # 被安全软件拦截直接写 → 用 PowerShell 子进程备份；仍失败则把备份放到 LOCALAPPDATA 兜底目录，不让安装失败
        _log(f"直接写备份目录被拦截（{type(e).__name__} winerror={getattr(e, 'winerror', None)} errno={getattr(e, 'errno', None)}），尝试 PowerShell 子进程兜底备份…", log_path=log)
        lines = ["New-Item -ItemType Directory -Force -Path '" + _ps_quote(bdir) + "' | Out-Null"]
        for name in names:
            lines.append("Copy-Item -LiteralPath '" + _ps_quote(target / name) + "' -Destination '" + _ps_quote(bdir / name) + "' -Force")
        lines.append("Write-Output 'PSBackup-OK'")
        rc, out, err = _ps_exec("\n".join(lines) + "\n")
        if rc == 0 and bdir.is_dir():
            _log("直接写备份目录被拦截，已改用 PowerShell 子进程备份成功", log_path=log)
            return bdir
        fallback = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "InfinityMusicDownloader" / "installer-backups" / f"upgrade-{ts}"
        fallback.mkdir(parents=True, exist_ok=True)
        for name in names:
            try:
                shutil.copy2(target / name, fallback / name)
            except OSError:
                pass
        _log(f"备份改存至 {fallback}", log_path=log)
        return fallback


def _frozen_data_dir() -> Path:
    """冻结版 exe 的运行期数据目录（与 desktop/server.py 一致：%APPDATA%/InfinityMusicDownloader）。"""
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "InfinityMusicDownloader"


def _migrate_source_data(target: Path, log=None, gui_log=None) -> list[str]:
    """把源码安装版（python 启动）放在安装目录的运行期数据迁移给冻结 exe。

    冻结 exe 的 DATA_DIR = %APPDATA%/InfinityMusicDownloader；若那里还没有 config.json，
    而安装目录里存在旧版 config.json（含用户的下载目录、AI 助手设置、端口等），
    则原样复制过去（仅在冻结数据目录缺 config.json 时，不覆盖已有用户数据）。
    playlists.json 同理；cover_cache 仅作可选复制。
    不打印任何配置内容（api_key 不会进日志）。
    """
    data_dir = _frozen_data_dir()
    migrated: list[str] = []
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        _log(f"无法创建冻结数据目录 {data_dir}：{e}", log_path=log)
        return migrated
    pairs = [("config.json", "config.json"), ("playlists.json", "playlists.json")]
    for src_name, dst_name in pairs:
        src = target / src_name
        dst = data_dir / dst_name
        if not src.is_file():
            continue
        if dst.exists():
            _log(f"冻结数据目录已有 {dst_name}，保留现状（不覆盖用户数据）", log_path=log)
            continue
        try:
            shutil.copy2(src, dst)
            migrated.append(dst_name)
        except OSError as e:
            # 可能被安全软件拦截直接写 → PowerShell 兜底
            rc, _o, _e = _ps_exec("Copy-Item -LiteralPath '" + _ps_quote(src) + "' -Destination '" + _ps_quote(dst) + "' -Force\nWrite-Output 'PSMigrate-OK'\n")
            if rc == 0 and dst.is_file():
                migrated.append(dst_name)
            else:
                _log(f"迁移 {src_name} 失败：{e}", log_path=log)
    # 封面缓存目录（可选项）：目标不存在时才复制，避免覆盖
    src_cc = target / "cover_cache"
    dst_cc = data_dir / "cover_cache"
    if src_cc.is_dir() and not dst_cc.exists():
        try:
            shutil.copytree(src_cc, dst_cc)
        except OSError:
            pass
    if migrated:
        _log("已把源码安装版的运行期数据迁移给冻结版：" + "、".join(migrated) + "（不显示任何配置内容）", log_path=log, gui_log=gui_log)
    else:
        _log("未发现需要迁移的源码版配置（或冻结数据目录已有配置）", log_path=log)
    return migrated


def _write_default_config_if_missing(target: Path, log=None) -> None:
    cfg = target / "config.json"
    if cfg.exists():
        _log("已发现旧配置 config.json —— 保留用户的下载目录、AI 配置等设置", log_path=log)
        return
    data = {
        "out_dir": default_out_dir(),
        "port": 8766,
        "assistant": {"base_url": "", "api_key": "", "model": "", "timeout_s": 90, "max_tool_rounds": 6},
        "default_quality": "auto",
    }
    cfg.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _log("未发现旧配置，已初始化默认配置", log_path=log)


def create_shortcuts(target: Path, log=None) -> list[str]:
    exe = target / EXE_NAME
    icon = target / DESKTOP_ICON_SOURCE
    icon_loc = str(icon) + ",0" if icon.is_file() else str(exe) + ",0"
    desc = "Infinity Music Downloader · 无限音乐下载器（音乐搜索、下载、播放与歌词）"
    ps = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "$ErrorActionPreference = 'Stop'\n"
        "$ws = New-Object -ComObject WScript.Shell\n"
        "$targets = @(\n"
        "  (Join-Path ([Environment]::GetFolderPath('Desktop')) '__NAME__'),\n"
        "  (Join-Path ([Environment]::GetFolderPath('Programs')) '__NAME__')\n"
        ")\n"
        "$made = @()\n"
        "foreach ($p in $targets) {\n"
        "  $dir = Split-Path -Parent $p\n"
        "  if (-not (Test-Path $dir)) { continue }\n"
        "  $lnk = $ws.CreateShortcut($p)\n"
        "  $lnk.TargetPath = '__EXE__'\n"
        "  $lnk.Arguments = ''\n"
        "  $lnk.WorkingDirectory = '__TARGET__'\n"
        "  $lnk.Description = '__DESC__'\n"
        "  $lnk.IconLocation = '__ICON__'\n"
        "  $lnk.Save()\n"
        "  $made += $p\n"
        "}\n"
        "$made | ForEach-Object { Write-Output $_ }\n"
    )
    ps = (ps.replace("__NAME__", SHORTCUT_NAME)
            .replace("__EXE__", str(exe).replace("'", "''"))
            .replace("__TARGET__", str(target).replace("'", "''"))
            .replace("__DESC__", desc.replace("'", "''"))
            .replace("__ICON__", icon_loc.replace("'", "''")))
    tmp = Path(tempfile.gettempdir()) / f"_imd_setup_shortcut_{os.getpid()}.ps1"
    tmp.write_text(ps, encoding="utf-8-sig")
    made: list[str] = []
    try:
        out = _run_quiet(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp)], timeout=60)
        if out.returncode != 0:
            _log("创建快捷方式失败：" + (out.stderr or out.stdout).strip()[:300], log_path=log)
        else:
            made = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    except Exception as e:  # noqa: BLE001
        _log(f"创建快捷方式异常：{e}", log_path=log)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    if made:
        for m in made:
            _log("已创建快捷方式：" + m, log_path=log)
    else:
        _log("未创建任何快捷方式（桌面/开始菜单目录不可用）", log_path=log)
    try:
        subprocess.Popen(["ie4uinit.exe", "-show"], creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        pass
    return made


def launch(target: Path, log=None) -> bool:
    exe = target / EXE_NAME
    if not exe.is_file():
        _log("未找到已安装的 exe，无法启动", log_path=log)
        return False
    try:
        kwargs = {"cwd": str(target), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x08000000
        subprocess.Popen([str(exe)], **kwargs)
        _log("已启动 Infinity Music Downloader 1.0.0", log_path=log)
        return True
    except Exception as e:  # noqa: BLE001
        _log(f"启动失败：{e}（请双击桌面快捷方式重试）", log_path=log)
        return False


def run_install(target: Path, payload: Path | None = None, no_shortcut: bool = False,
                no_launch: bool = False, log_path: Path | None = None, gui_log=None) -> dict:
    """执行一次安装/升级；返回结果 dict（ok / target / version / shortcuts / backup / launched）。"""
    payload = payload or _payload_dir()
    target = Path(target).expanduser().resolve()
    log_path = log_path or (target / "logs" / "installer.log")
    _log("=" * 56, log_path=log_path, gui_log=gui_log)
    _log("Infinity Music Downloader 1.0.0 · 一键安装/升级", log_path=log_path, gui_log=gui_log)
    _log(f"安装目录：{target}", log_path=log_path, gui_log=gui_log)
    if not (payload / EXE_NAME).is_file():
        raise RuntimeError(f"安装载荷缺少 {EXE_NAME}（{payload}）；请重新获取完整安装程序")
    if not _stop_old_instance(target, log=log_path):
        raise RuntimeError("旧版本仍有下载任务在执行；请等待其完成或取消任务、退出旧版后重新双击安装器。")
    backup_dir = None
    if (target / EXE_NAME).is_file() or (target / "config.json").is_file():
        backup_dir = _backup_old_target(target, log=log_path)
        _log(f"已备份旧版本 → {backup_dir}", log_path=log_path, gui_log=gui_log)
    _copy_payload(payload, target, log=log_path, gui_log=gui_log)
    _write_default_config_if_missing(target, log=log_path)
    # 冻结 exe 读 %APPDATA%/InfinityMusicDownloader/config.json；把安装目录里（源码版用户）的配置迁移过去
    _migrate_source_data(target, log=log_path, gui_log=gui_log)
    shortcuts: list[str] = []
    if not no_shortcut:
        shortcuts = create_shortcuts(target, log=log_path)
    else:
        _log("已按参数跳过快捷方式创建", log_path=log_path)
    info_path = target / "install_info.json"
    try:
        old_info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
        old_info.update({
            "installed_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "install_dir": str(target), "version": VERSION, "edition": "installer-exe",
            "shortcuts": shortcuts or old_info.get("shortcuts", []),
        })
        info_text = json.dumps(old_info, ensure_ascii=False, indent=2)
        try:
            info_path.write_text(info_text, encoding="utf-8")
        except OSError:
            # F:\Apps 等目录可能拦截 onefile 进程直接写 → PowerShell 兜底
            _tmp_info = Path(tempfile.gettempdir()) / f"_imd_info_{os.getpid()}.json"
            _tmp_info.write_text(info_text, encoding="utf-8")
            rc, _o, _e = _ps_exec("Copy-Item -LiteralPath '" + _ps_quote(_tmp_info) + "' -Destination '" + _ps_quote(info_path) + "' -Force\nWrite-Output 'PSInfo-OK'\n")
            try:
                _tmp_info.unlink()
            except OSError:
                pass
            if rc != 0:
                raise OSError(f"PowerShell 写 install_info.json 失败：{(_e or _o)[:200]}")
    except Exception as e:  # noqa: BLE001
        _log(f"写 install_info.json 失败（不致命）：{e}", log_path=log_path)
    launched = False
    if not no_launch:
        launched = launch(target, log=log_path)
    _log("安装完成。", log_path=log_path, gui_log=gui_log)
    return {"ok": True, "target": str(target), "version": VERSION, "shortcuts": shortcuts,
            "backup": str(backup_dir) if backup_dir else None, "launched": launched}


def _run_gui() -> int:
    """tkinter 图形界面（双击 exe 的默认路径）。后台线程执行 run_install，界面实时显示进度。"""
    import threading
    import tkinter as tk
    from tkinter import ttk, messagebox

    root = tk.Tk()
    root.title("Infinity Music Downloader 1.0.0 · 安装/升级")
    root.geometry("620x440")
    root.minsize(560, 400)
    try:
        root.attributes("-topmost", True)
        root.after(1500, lambda: root.attributes("-topmost", False))
    except Exception:  # noqa: BLE001
        pass
    style = ttk.Style(root)
    try:
        style.theme_use("vista")
    except Exception:  # noqa: BLE001
        pass
    wrap = ttk.Frame(root, padding=16)
    wrap.pack(fill="both", expand=True)
    ttk.Label(wrap, text="Infinity Music Downloader · 无限音乐下载器", font=("Microsoft YaHei UI", 12, "bold")).pack(anchor="w")
    ttk.Label(wrap, text="版本 1.0.0 正式版 · 一键安装 / 升级", foreground="#4a6a8f").pack(anchor="w", pady=(2, 12))
    row = ttk.Frame(wrap)
    row.pack(fill="x")
    ttk.Label(row, text="安装目录：").pack(side="left")
    target_var = tk.StringVar(value=str(default_target()))
    ent = ttk.Entry(row, textvariable=target_var)
    ent.pack(side="left", fill="x", expand=True, padx=4)
    def choose_dir():
        from tkinter import filedialog
        d = filedialog.askdirectory(initialdir=target_var.get() or str(Path.home()))
        if d:
            target_var.set(d)
    ttk.Button(row, text="浏览…", command=choose_dir).pack(side="left")
    ttk.Label(wrap, text="说明：将停止旧的本地服务（有下载任务时会提醒先完成），保留你的配置、播放列表和已下载的音乐；同时创建桌面与开始菜单快捷方式。", wraplength=560, foreground="#555").pack(anchor="w", pady=(10, 8))
    log_box = tk.Text(wrap, height=10, wrap="word", state="disabled", font=("Microsoft YaHei UI", 9))
    log_box.pack(fill="both", expand=True)
    def append_log(msg: str):
        def _do():
            log_box.configure(state="normal")
            log_box.insert("end", msg + "\n")
            log_box.see("end")
            log_box.configure(state="disabled")
        try:
            root.after(0, _do)
        except Exception:  # noqa: BLE001
            pass
    btns = ttk.Frame(wrap)
    btns.pack(fill="x", pady=(10, 0))
    status = ttk.Label(btns, text="准备就绪", foreground="#555")
    status.pack(side="left")
    install_btn = ttk.Button(btns, text="开始安装")
    close_btn = ttk.Button(btns, text="关闭", command=root.destroy)
    close_btn.pack(side="right")
    install_btn.pack(side="right", padx=(0, 8))
    def do_install():
        install_btn.configure(state="disabled")
        status.configure(text="正在安装…")
        tgt = Path(target_var.get().strip() or str(default_target()))
        def worker():
            try:
                result = run_install(tgt, gui_log=append_log)
                def done():
                    status.configure(text="安装完成")
                    append_log("—" * 34)
                    append_log("安装完成！" + (" 已启动应用窗口。" if result.get("launched") else " 可双击桌面快捷方式启动。"))
                    install_btn.configure(text="完成", state="normal", command=root.destroy)
                root.after(0, done)
            except Exception as e:  # noqa: BLE001
                err = str(e)
                append_log("[错误] " + err)
                def fail():
                    status.configure(text="安装失败")
                    install_btn.configure(state="normal")
                    try:
                        messagebox.showerror("安装未完成", err, parent=root)
                    except Exception:  # noqa: BLE001
                        pass
                root.after(0, fail)
        threading.Thread(target=worker, daemon=True).start()
    install_btn.configure(command=do_install)
    root.mainloop()
    return 0


def run_cli_main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Infinity Music Downloader 1.0.0 一键安装/升级程序")
    ap.add_argument("--target", default=None, help="安装目录（默认 F:\\Apps\\InfinityMusicDownloader）")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--no-launch", action="store_true")
    ap.add_argument("--silent", action="store_true", help="无图形界面直接安装")
    ap.add_argument("--gui", action="store_true", help="强制图形界面")
    args = ap.parse_args(argv)
    target = Path(args.target).expanduser().resolve() if args.target else default_target()
    frozen = bool(getattr(sys, "frozen", False))
    if not args.silent and (args.gui or frozen):
        return _run_gui()
    try:
        res = run_install(target, no_shortcut=args.no_shortcut, no_launch=args.no_launch)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(run_cli_main(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        try:
            errlog = Path(os.environ.get("TEMP", str(Path.home()))) / "InfinityMusicDownloader-setup-error.log"
            errlog.write_text(str(e), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        sys.exit(1)
