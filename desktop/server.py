#!/usr/bin/env python3
"""Infinity Music Downloader（无限音乐下载器）— 本地 HTTP 服务 + 下载任务引擎。

纯 Python 标准库；只监听 127.0.0.1，不对外开放。
既服务自带的网页界面（web/index.html），也向 Agent（WorkBuddy / dsh / CLI）
暴露同一套 JSON API。支持单曲、多曲批量、整张/勾选专辑下载、按歌词搜歌名，
以及本地曲库索引、HTTP Range 音频流与在线试听代理（供播放器使用）。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

_SOURCE_DIR = Path(__file__).resolve().parent
_FROZEN = bool(getattr(sys, "frozen", False))
if _FROZEN:
    # PyInstaller onefile：web 资产在 sys._MEIPASS；运行期数据（config/logs/playlists/covers）放 %APPDATA%。
    APP_DIR = _SOURCE_DIR
    DATA_DIR = Path(os.environ.get("APPDATA") or Path(sys.executable).resolve().parent) / "InfinityMusicDownloader"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        DATA_DIR = Path(sys.executable).resolve().parent
    WEB_DIR = Path(getattr(sys, "_MEIPASS", _SOURCE_DIR)) / "web"
else:
    APP_DIR = _SOURCE_DIR
    DATA_DIR = APP_DIR
    WEB_DIR = APP_DIR / "web"
sys.path.insert(0, str(APP_DIR))

import kuwo  # noqa: E402
import playlists as playlist_store  # noqa: E402
import covers  # noqa: E402
from kuwo import KuwoError, UA, safe_name  # noqa: E402

CONFIG_PATH = DATA_DIR / "config.json"
LOG_DIR = DATA_DIR / "logs"
# 运行期数据（开发态与源码同目录；冻结态在 %APPDATA%/InfinityMusicDownloader）
playlist_store.PLAYLISTS_PATH = DATA_DIR / "playlists.json"
covers.COVER_CACHE_DIR = DATA_DIR / "cover_cache"
APP_ID = "infinity-music-downloader"
APP_VERSION = "1.0.0"
# 旧版 APP_ID：仅用于启动时识别旧实例并平滑迁移，绝不用于新实例展示或端口发现。
LEGACY_APP_IDS = ("kuwo-album-downloader",)
APP_TITLE = "Infinity Music Downloader（无限音乐下载器）"
DEFAULT_PORT = 8765
AUDIO_EXTS = ("flac", "mp3", "aac", "ogg", "wav", "m4a")
AUDIO_MIME = {
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "aac": "audio/aac",
}
PLAYER_MAX_LYRIC_BYTES = 4 * 1024 * 1024
STREAM_QUALITIES = ("mp3_128", "mp3_320", "flac")
ONLINE_STREAM_TIMEOUT = 25
STREAM_CHUNK_SIZE = 64 * 1024
VENDOR_DIR = WEB_DIR / "vendor"
MASCOT_DIR = WEB_DIR / "mascot"
UI_V2_DIR = WEB_DIR / "ui-v2"
VENDOR_MIME = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
}


# ---------------------------------------------------------------------------
# stdio / logging (pythonw 下 stdout 为 None)
# ---------------------------------------------------------------------------

def _ensure_stdio() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = open(LOG_DIR / "server.log", "a", encoding="utf-8", buffering=1)
    except Exception:  # noqa: BLE001
        f = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def _setup_logging() -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers: list[logging.Handler] = [
            RotatingFileHandler(LOG_DIR / "server.log", maxBytes=2 * 1024 * 1024,
                                backupCount=1, encoding="utf-8")
        ]
    except Exception:  # noqa: BLE001
        handlers = []
    if sys.stdout is not None:
        try:
            if sys.stdout is not sys.__stdout__ or sys.stdout.isatty():
                pass
        except Exception:  # noqa: BLE001
            pass
    logging.basicConfig(level=logging.INFO, handlers=handlers or None,
                        format="%(asctime)s %(levelname)s %(message)s")


# ---------------------------------------------------------------------------
# Config（基础层在 config_store.py：严格读/原子写/写后校验/默认质量与端口规范化）
# ---------------------------------------------------------------------------

import config_store as _cfg_store  # noqa: E402

CONFIG_LOCK = threading.Lock()
_config_lock_owner = {"lock": CONFIG_LOCK}
ASSISTANT_DEFAULTS = _cfg_store.default_assistant()
QUALITIES = _cfg_store.QUALITIES


def _default_out_dir() -> str:
    return _cfg_store.default_out_dir()


def _normalize_assistant(raw: object) -> dict:
    """把 config.json 的 assistant 子对象补全为固定结构（缺省全部为空，不预填任何厂商）。"""
    return _cfg_store.normalize_assistant(raw)


def _public_config(cfg: dict) -> dict:
    """GET/POST /api/config 的对外配置：out_dir / port / default_quality（+ load_error），绝不包含 assistant / api_key。"""
    return _cfg_store.public_config(cfg)


def _cfg_lock():
    """配置锁以 server.CONFIG_LOCK 为准（测试若替换它也能生效）。"""
    if _config_lock_owner.get("lock") is not CONFIG_LOCK:
        _config_lock_owner["lock"] = CONFIG_LOCK
    return _config_lock_owner["lock"]


def load_config() -> dict:
    """严格读取配置：损坏/占用时抛 ConfigError（不静默回退默认值、不覆盖原文件）。"""
    return _cfg_store.load_config(CONFIG_PATH, strict=True, default_port=DEFAULT_PORT)


def load_config_or_default() -> dict:
    """非致命读取（仅用于界面提示/AI 子配置）：失败时带 load_error 字段，绝不抛异常。"""
    return _cfg_store.load_config(CONFIG_PATH, strict=False, default_port=DEFAULT_PORT)


def save_config_updates(updates: dict) -> dict:
    """读-改-写合并保存（保留未知顶层键）；原子替换并写后校验，损坏配置不覆盖。返回写入后的完整 cfg。"""
    return _cfg_store.merge_save(CONFIG_PATH, updates, lock=_cfg_lock(), default_port=DEFAULT_PORT)


def save_config(cfg: dict) -> None:
    """整份保存：原子写 + 写后校验；损坏的现有配置不会被覆盖（抛 ConfigError）。"""
    _cfg_store.merge_save(CONFIG_PATH, dict(cfg or {}), lock=_cfg_lock(), default_port=DEFAULT_PORT)


def save_assistant_config(updates: dict) -> dict:
    """只更新 config.json 的 assistant 子对象，保留 out_dir / port / default_quality 及其他顶层键。"""
    cur = load_config_or_default()
    asst = _normalize_assistant(cur.get("assistant"))
    asst.update(updates or {})
    save_config_updates({"assistant": asst})
    return dict(asst)


def _assistant_cfg() -> dict:
    try:
        return _normalize_assistant(load_config_or_default().get("assistant"))
    except Exception:  # noqa: BLE001
        return dict(ASSISTANT_DEFAULTS)


def _default_quality() -> str:
    """当前默认下载质量（auto/flac/mp3_320/mp3_128）：配置损坏时退回 auto，不阻断任务。"""
    try:
        return _cfg_store.normalize_quality(load_config_or_default().get("default_quality"))
    except Exception:  # noqa: BLE001
        return "auto"


PICKER_LOCK = threading.Lock()


def pick_directory(initial: str = "") -> str | None:
    """Open the native Windows folder picker (SHBrowseForFolder); None if cancelled."""
    if os.name != "nt":
        raise KuwoError("系统文件夹选择框仅支持 Windows，请手动输入路径")
    if not PICKER_LOCK.acquire(blocking=False):
        raise KuwoError("文件夹选择框已经打开")
    try:
        import ctypes
        from ctypes import wintypes

        class BrowseInfoW(ctypes.Structure):
            _fields_ = [
                ("hwndOwner", wintypes.HWND),
                ("pidlRoot", ctypes.c_void_p),
                ("pszDisplayName", wintypes.LPWSTR),
                ("lpszTitle", wintypes.LPCWSTR),
                ("ulFlags", wintypes.UINT),
                ("lpfn", ctypes.c_void_p),
                ("lParam", wintypes.LPARAM),
                ("iImage", ctypes.c_int),
            ]

        BIF_RETURNONLYFSDIRS = 0x0001
        BIF_DONTGOBELOWDOMAIN = 0x0002
        BIF_EDITBOX = 0x0010
        BIF_NEWDIALOGSTYLE = 0x0040
        BFFM_INITIALIZED = 1
        BFFM_SETSELECTIONW = 0x0400 + 103  # WM_USER + 103

        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        ole32 = ctypes.windll.ole32
        shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BrowseInfoW)]
        shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
        shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM]

        start = (initial or "").strip() or load_config().get("out_dir") or ""
        if not os.path.isdir(start):
            start = os.path.expanduser("~")
        start_buf = ctypes.create_unicode_buffer(start) if start else None
        cb_ref: list = []

        def _callback(hwnd, msg, _lparam, _lpdata):
            if msg == BFFM_INITIALIZED and start_buf is not None:
                user32.SendMessageW(hwnd, BFFM_SETSELECTIONW, 1,
                                    ctypes.addressof(start_buf))
            return 0

        cb_type = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND,
                                     wintypes.UINT, wintypes.LPARAM, wintypes.LPARAM)
        cb = cb_type(_callback)
        cb_ref.append(cb)  # keep alive until SHBrowseForFolderW returns

        bi = BrowseInfoW()
        bi.hwndOwner = user32.GetForegroundWindow()
        bi.lpszTitle = "选择下载目录"
        bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_DONTGOBELOWDOMAIN | BIF_EDITBOX | BIF_NEWDIALOGSTYLE
        bi.lpfn = ctypes.cast(cb, ctypes.c_void_p)

        hr = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
        did_init = hr in (0, 1)
        try:
            pidl = shell32.SHBrowseForFolderW(ctypes.byref(bi))
            if not pidl:
                return None
            try:
                buf = ctypes.create_unicode_buffer(32768)
                if shell32.SHGetPathFromIDListW(pidl, buf):
                    return buf.value
                return None
            finally:
                ole32.CoTaskMemFree(pidl)
        finally:
            if did_init:
                ole32.CoUninitialize()
    finally:
        PICKER_LOCK.release()


# ---------------------------------------------------------------------------
# Job engine
# ---------------------------------------------------------------------------

class Job:
    """一次下载任务：kind=album 保留专辑目录/曲目序号约定；song/songs 复用同一引擎。"""

    def __init__(self, album: dict, tracks: list[dict], quality: str = "auto",
                 lyric: bool = True, overwrite: bool = False, out_root: str | None = None,
                 kind: str = "album", title: str = ""):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind if kind in ("album", "song", "songs") else "album"
        self.album = {
            "albumid": str(album.get("albumid") or ""),
            "name": str(album.get("name") or ("单曲合集" if self.kind == "songs" else "未知专辑")),
            "artist": str(album.get("artist") or ""),
            "cover": str(album.get("cover") or ""),
        }
        if title:
            self.title = str(title)
        elif self.kind == "songs":
            self.title = self.album["name"]
        else:
            bits = [self.album["name"]]
            if self.album["artist"]:
                bits.append(self.album["artist"])
            self.title = " - ".join(bits)
        self.quality = quality if quality in kuwo.QUALITY_PREFS else "auto"
        self.lyric = bool(lyric)
        self.overwrite = bool(overwrite)
        cfg = load_config()
        self.out_root = os.path.abspath(out_root or cfg["out_dir"])
        folder_bits = [self.album["name"]]
        if self.album["artist"]:
            folder_bits.append(self.album["artist"])
        self.folder_name = safe_name(" - ".join(folder_bits))
        self.out_dir = os.path.join(self.out_root, self.folder_name)
        self.items: list[dict] = []
        for idx, t in enumerate(tracks, 1):
            hl = t.get("has_lossless")
            if self.kind == "album":
                try:
                    no = int(t.get("no") or 0)
                except (TypeError, ValueError):
                    no = 0
                if no < 1:
                    no = idx
            else:
                # 单曲固定 01；多曲按提交顺序编号，不沿用搜索结果里的其他序号。
                no = idx
            self.items.append({
                "index": no,
                "rid": str(t.get("rid") or ""),
                "title": str(t.get("name") or ""),
                "artist": str(t.get("artist") or ""),
                "duration": int(t.get("duration") or 0),
                "has_lossless": hl if isinstance(hl, bool) else None,
                "status": "pending",  # pending resolving downloading done skipped failed cancelled
                "percent": 0.0, "bytes": 0, "total": 0, "speed": 0.0,
                "format": "", "bitrate": 0, "path": "", "lyric_path": "",
                "error": "", "note": "",
            })
        self.status = "queued"  # queued running completed cancelled
        self.created = time.time()
        self.started_at = 0.0
        self.finished_at = 0.0
        self.cancel_evt = threading.Event()
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None

    # -- names ------------------------------------------------------------
    @staticmethod
    def base_name(item: dict) -> str:
        title = safe_name(item["title"] or item["rid"])
        artist = safe_name(item["artist"]) if item["artist"] else ""
        stem = f"{item['index']:02d} {title}"
        if artist:
            stem += f" - {artist}"
        return stem[:170]

    def _find_existing(self, stem: str) -> str:
        for ext in AUDIO_EXTS:
            p = os.path.join(self.out_dir, f"{stem}.{ext}")
            try:
                if os.path.isfile(p) and os.path.getsize(p) > 0:
                    return p
            except OSError:
                pass
        return ""

    # -- lifecycle --------------------------------------------------------
    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, name=f"job-{self.id}", daemon=True)
        self.thread.start()

    def cancel(self) -> None:
        self.cancel_evt.set()
        if self.status == "queued":
            with self.lock:
                for it in self.items:
                    if it["status"] == "pending":
                        it["status"] = "cancelled"
                        it["note"] = "已取消"
                self.status = "cancelled"
                self.finished_at = time.time()

    def _set(self, item: dict, **kw) -> None:
        with self.lock:
            item.update(kw)

    def _run(self) -> None:
        with self.lock:
            if self.cancel_evt.is_set():
                self.status = "cancelled"
                self.finished_at = time.time()
                return
            self.status = "running"
            self.started_at = time.time()
        logging.info("job %s start: %s - %s (%d tracks, quality=%s) -> %s",
                     self.id, self.album["name"], self.album["artist"], len(self.items),
                     self.quality, self.out_dir)

        for item in self.items:
            if self.cancel_evt.is_set():
                if item["status"] == "pending":
                    self._set(item, status="cancelled", note="已取消")
                continue
            self._process(item)
            if item["status"] == "done" and not self.cancel_evt.is_set():
                time.sleep(0.2)
        self._finish()

    def _finish(self) -> None:
        with self.lock:
            self.status = "cancelled" if self.cancel_evt.is_set() else "completed"
            self.finished_at = time.time()
        logging.info("job %s finished: %s", self.id, self.status)

    def _process(self, item: dict) -> None:
        rid = item["rid"]
        self._set(item, status="resolving", percent=0.0, bytes=0, total=0, speed=0.0,
                  error="", note="", format="", bitrate=0, path="", lyric_path="")
        if self.cancel_evt.is_set():
            self._set(item, status="cancelled", note="已取消")
            return

        # 1) target file name is based on track number/title/artist, independent of ext
        stem = self.base_name(item)

        # 2) resolve direct url for the preferred quality (auto / flac / mp3_320 / mp3_128)
        try:
            info = kuwo.resolve_track_url(rid, self.quality, item["has_lossless"])
        except Exception as e:  # noqa: BLE001
            self._set(item, status="failed", speed=0.0, error=_friendly_error(e))
            logging.warning("job %s %s resolve failed: %s", self.id, rid, e)
            return
        if self.cancel_evt.is_set():
            self._set(item, status="cancelled", note="已取消")
            return

        ext = (info.get("format") or "mp3").lower()
        bitrate = int(info.get("bitrate") or 0)
        path = os.path.join(self.out_dir, f"{stem}.{ext}")
        tmp = path + ".part"

        # skip only when this exact target file already exists (allows mp3 -> flac upgrade)
        if not self.overwrite:
            try:
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    size = os.path.getsize(path)
                    self._set(item, status="skipped", percent=100.0, bytes=size, total=size,
                              path=path, format=ext, bitrate=bitrate, note="文件已存在，跳过")
                    return
            except OSError:
                pass

        try:
            os.makedirs(self.out_dir, exist_ok=True)
        except OSError as e:
            self._set(item, status="failed", speed=0.0, error=f"无法创建下载目录: {e}")
            return
        self._set(item, status="downloading", format=ext, bitrate=bitrate)

        if not self._download(info["url"], tmp, item):
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            return
        try:
            os.replace(tmp, path)
        except OSError as e:
            self._set(item, status="failed", speed=0.0, error=f"保存文件失败: {e}")
            return

        size = os.path.getsize(path)
        note = ""
        if ext != "flac" and self.quality in ("auto", "flac"):
            note = "无损不可用，已降级"
        elif ext == "mp3" and bitrate and bitrate <= 128 and self.quality in ("auto", "mp3_320"):
            note = "已降级为 MP3 128K"
        self._set(item, status="done", percent=100.0, bytes=size, total=size or item["total"],
                  speed=0.0, path=path, note=note)

        # 3) lyric (optional, failure does not fail the track)
        if self.lyric and not self.cancel_evt.is_set():
            try:
                _, lrc = kuwo.get_lyric(rid)
                if lrc.strip():
                    lrc_path = os.path.join(self.out_dir, f"{stem}.lrc")
                    with open(lrc_path, "w", encoding="utf-8") as f:
                        f.write(lrc)
                    self._set(item, lyric_path=lrc_path)
                else:
                    self._set(item, note=(note + "；" if note else "") + "无歌词")
            except Exception as e:  # noqa: BLE001
                logging.info("job %s %s lyric failed: %s", self.id, rid, e)
                self._set(item, note=(note + "；" if note else "") + "歌词获取失败")

    def _download(self, url: str, tmp: str, item: dict) -> bool:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        last_t = time.time()
        last_b = 0
        try:
            with urllib.request.urlopen(req, timeout=45) as r, open(tmp, "wb") as f:
                try:
                    total = int(r.headers.get("Content-Length") or 0)
                except ValueError:
                    total = 0
                self._set(item, total=total)
                done = 0
                while True:
                    if self.cancel_evt.is_set():
                        self._set(item, status="cancelled", speed=0.0, note="已取消")
                        return False
                    chunk = r.read(128 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    if now - last_t >= 0.4:
                        speed = (done - last_b) / max(1e-6, now - last_t)
                        last_t, last_b = now, done
                        pct = (done * 100.0 / total) if total else 0.0
                        self._set(item, bytes=done, speed=speed,
                                  percent=round(min(pct, 99.9), 1))
            return True
        except Exception as e:  # noqa: BLE001
            if self.cancel_evt.is_set():
                self._set(item, status="cancelled", speed=0.0, note="已取消")
            else:
                self._set(item, status="failed", speed=0.0, error=_friendly_error(e))
                logging.warning("job %s %s download failed: %s", self.id, item["rid"], e)
            return False

    def snapshot(self) -> dict:
        with self.lock:
            items = [dict(it) for it in self.items]
            status, started, finished = self.status, self.started_at, self.finished_at
        total = len(items)
        counts = {"done": 0, "skipped": 0, "failed": 0, "cancelled": 0, "pending": 0,
                  "resolving": 0, "downloading": 0}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        finished_n = counts["done"] + counts["skipped"] + counts["failed"] + counts["cancelled"]
        current = None
        for it in items:
            if it["status"] in ("downloading", "resolving"):
                current = {"index": it["index"], "title": it["title"],
                           "status": it["status"], "percent": it["percent"],
                           "speed": it["speed"], "bytes": it["bytes"], "total": it["total"]}
                break
        progress = float(finished_n)
        if current:
            progress += (current["percent"] / 100.0) if current["status"] == "downloading" else 0.02
        progress = round(min(100.0, progress * 100.0 / total), 1) if total else 0.0
        return {
            "id": self.id, "kind": self.kind, "title": self.title,
            "status": status, "album": self.album,
            "quality": self.quality, "lyric": self.lyric, "overwrite": self.overwrite,
            "out_root": self.out_root, "out_dir": self.out_dir,
            "created": self.created, "started_at": started, "finished_at": finished,
            "counts": counts, "finished": finished_n, "total": total,
            "progress": progress, "current": current,
            "items": items,
        }


def _friendly_error(e: Exception) -> str:
    msg = str(e) or e.__class__.__name__
    if isinstance(e, KuwoError) or "no download url" in msg:
        if "no download url" in msg:
            return "无法获取下载地址（可能无版权或需付费）"
        return msg[:160]
    if isinstance(e, urllib.error.HTTPError):
        return f"下载失败：HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"网络错误：{e.reason}"
    if "timed out" in msg.lower() or "timeout" in msg.lower():
        return "网络超时"
    return msg[:160]


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()


def _running_job() -> Job | None:
    with JOBS_LOCK:
        for job in JOBS.values():
            if job.status in ("queued", "running"):
                return job
    return None


def _prune_jobs() -> None:
    # 淘汰旧任务前先把成功条目的相对路径回写到播放列表（避免任务被淘汰后还没回写）。
    try:
        _reconcile_playlist_items()
    except Exception:  # noqa: BLE001
        logging.exception("playlist reconcile before prune failed")
    with JOBS_LOCK:
        finished = [(j.finished_at or j.created, jid) for jid, j in JOBS.items()
                    if j.status in ("completed", "cancelled")]
        if len(finished) > 12:
            finished.sort()
            for _, jid in finished[:-12]:
                JOBS.pop(jid, None)


def _song_public(song: "kuwo.Song") -> dict:
    """统一单曲输出字段（name 为规范字段，title 为兼容别名）。"""
    qualities = [{
        "format": q.format, "bitrate": q.bitrate, "level": q.level,
        "size": q.size, "size_bytes": q.size_bytes,
    } for q in song.qualities]
    has_lossless = None
    if song.qualities:
        has_lossless = any(q.format.lower() == "flac" for q in song.qualities)
    return {
        "rid": str(song.rid),
        "name": song.title,
        "title": song.title,
        "artist": song.artist or "",
        "album": song.album or "",
        "duration": int(song.duration or 0),
        "cover": song.cover or "",
        "has_lossless": has_lossless,
        "qualities": qualities,
    }


def _lyric_public(item: dict) -> dict:
    """规范化歌词搜索条目，保证契约字段始终存在。"""
    name = str(item.get("name") or item.get("title") or "")
    out = {
        "rid": str(item.get("rid") or ""),
        "name": name,
        "title": str(item.get("title") or name),
        "artist": str(item.get("artist") or ""),
        "album": str(item.get("album") or ""),
        "duration": int(item.get("duration") or 0),
        "cover": str(item.get("cover") or ""),
        "has_lossless": item.get("has_lossless") if isinstance(item.get("has_lossless"), bool) else None,
        "lyric_snippet": str(item.get("lyric_snippet") or ""),
        "matched_line": str(item.get("matched_line") or ""),
        "score": round(float(item.get("score") or 0), 1),
        "qualities": item.get("qualities") if isinstance(item.get("qualities"), list) else [],
    }
    return out


# ---------------------------------------------------------------------------
# Local player: safe relative paths, library index, Range parsing
# ---------------------------------------------------------------------------

class PlayerPathError(Exception):
    """播放器路径校验失败（默认 400；调用方可以指定状态码）。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _out_dir_abs() -> str:
    return os.path.abspath(str(load_config().get("out_dir") or ""))


def _validate_relative_path(raw: object) -> str:
    """只接受 out_dir 下的相对路径：拒绝绝对路径、盘符、UNC、..、NUL。"""
    if not isinstance(raw, str) or not raw or not raw.strip():
        raise PlayerPathError("缺少 path 参数")
    if "\x00" in raw:
        raise PlayerPathError("非法路径")
    norm = raw.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise PlayerPathError("非法路径：必须使用下载目录内的相对路径")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise PlayerPathError("非法路径：禁止目录穿越")
    # Windows 文件名不允许冒号；同时避免任何变体盘符/ADS 绕过。
    if any(":" in p for p in parts):
        raise PlayerPathError("非法路径")
    return os.path.join(*parts)


def _resolve_under_out_dir(raw: object) -> tuple[str, str]:
    """返回 (绝对路径, 真实根目录)；确保词法与 realpath 都在 out_dir 根内。"""
    rel = _validate_relative_path(raw)
    root = _out_dir_abs()
    root_real = os.path.realpath(root)
    candidate = os.path.abspath(os.path.join(root, rel))
    try:
        if os.path.commonpath([os.path.normcase(root), os.path.normcase(candidate)]) != os.path.normcase(root):
            raise PlayerPathError("非法路径：超出下载目录")
        candidate_real = os.path.realpath(candidate)
        if os.path.commonpath([os.path.normcase(root_real), os.path.normcase(candidate_real)]) != os.path.normcase(root_real):
            raise PlayerPathError("非法路径：超出下载目录")
    except ValueError as e:
        raise PlayerPathError("非法路径：超出下载目录") from e
    return candidate, root_real


def _resolve_audio_path(raw: object) -> tuple[str, str]:
    candidate, _ = _resolve_under_out_dir(raw)
    ext = os.path.splitext(candidate)[1].lower().lstrip(".")
    if ext not in AUDIO_MIME:
        raise PlayerPathError("不支持的音频格式")
    return candidate, ext


def _resolve_lyric_path(raw: object) -> str:
    candidate, root_real = _resolve_under_out_dir(raw)
    ext = os.path.splitext(candidate)[1].lower().lstrip(".")
    if ext == "lrc":
        lrc_path = candidate
    elif ext in AUDIO_MIME:
        lrc_path = os.path.splitext(candidate)[0] + ".lrc"
    else:
        raise PlayerPathError("不支持的歌词路径")
    try:
        lrc_real = os.path.realpath(lrc_path)
        if os.path.commonpath([os.path.normcase(root_real), os.path.normcase(lrc_real)]) != os.path.normcase(root_real):
            raise PlayerPathError("非法路径：超出下载目录")
    except ValueError as e:
        raise PlayerPathError("非法路径：超出下载目录") from e
    return lrc_path


def _parse_track_meta(filename: str) -> tuple[str, str]:
    """从下载文件名解析 (title, artist)：`03 晴天 - 周杰伦.mp3` -> (晴天, 周杰伦)。"""
    stem = os.path.splitext(filename)[0]
    clean = re.sub(r"^\s*\d{1,3}(?:[._-]+\s*|\s+)", "", stem, count=1).strip() or stem
    if " - " in clean:
        title, artist = clean.rsplit(" - ", 1)
        return (title.strip() or stem), artist.strip()
    return clean, ""


def _library_payload() -> dict:
    """列出 out_dir 下非空音频及同名 .lrc 状态；只返回相对路径与元数据。"""
    root = _out_dir_abs()
    root_real = os.path.realpath(root)
    root_norm = os.path.normcase(root_real)
    seen_dirs = {root_norm}
    tracks: list[dict] = []
    if os.path.isdir(root):
        for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            # 不跟随符号链接 / Windows junction / 回环目录，避免遍历越界或重复。
            pruned: list[str] = []
            for d in sorted(dirnames):
                child = os.path.join(dirpath, d)
                try:
                    if os.path.islink(child):
                        continue
                    if hasattr(os.path, "isjunction") and os.path.isjunction(child):
                        continue
                    child_real = os.path.realpath(child)
                    child_norm = os.path.normcase(child_real)
                    if child_norm in seen_dirs:
                        continue
                    if os.path.commonpath([root_norm, child_norm]) != root_norm:
                        continue
                    seen_dirs.add(child_norm)
                    pruned.append(d)
                except (OSError, ValueError):
                    continue
            dirnames[:] = pruned
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower().lstrip(".")
                if ext not in AUDIO_MIME:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    if not os.path.isfile(full) or os.path.getsize(full) <= 0:
                        continue
                    full_real = os.path.realpath(full)
                    if os.path.commonpath([root_norm, os.path.normcase(full_real)]) != root_norm:
                        continue
                    rel = os.path.relpath(full, root).replace(os.sep, "/")
                    folder = os.path.dirname(rel)
                    lyric_rel = os.path.splitext(rel)[0] + ".lrc"
                    lyric_full = os.path.join(root, *lyric_rel.split("/"))
                    has_lyric = False
                    if os.path.isfile(lyric_full):
                        lyric_real = os.path.realpath(lyric_full)
                        has_lyric = (os.path.commonpath([root_norm, os.path.normcase(lyric_real)])
                                     == root_norm)
                    title, artist = _parse_track_meta(fn)
                    tracks.append({
                        "id": rel,
                        "path": rel,
                        "cover": "/api/cover?path=" + quote(rel, safe=""),
                        "filename": fn,
                        "folder": folder,
                        "title": title,
                        "artist": artist,
                        "album": folder.split("/")[-1] if folder else "本地曲库",
                        "ext": ext,
                        "size": os.path.getsize(full),
                        "mtime": int(os.path.getmtime(full)),
                        "has_lyric": has_lyric,
                        "lyric_path": lyric_rel if has_lyric else None,
                    })
                except (OSError, ValueError):
                    continue
    tracks.sort(key=lambda t: (t["folder"].casefold(), t["filename"].casefold(), t["path"]))
    return {"ok": True, "count": len(tracks), "tracks": tracks}


# ---------------------------------------------------------------------------
# Playlists (1.0.0-beta.2): storage glue + state machine + HTTP operations
# ---------------------------------------------------------------------------

_PLAYLISTS_DEFAULT = DATA_DIR / "playlists.json"
PLAYLISTS_PATH = _PLAYLISTS_DEFAULT
PLAYLISTS_LOCK = playlist_store.PLAYLISTS_LOCK
PLAYLIST_STATES = ("downloaded", "downloading", "pending", "missing")


def _playlists_path():
    """当前 playlists.json 路径（测试可改 server.PLAYLISTS_PATH 或 playlists.PLAYLISTS_PATH）。"""
    if PLAYLISTS_PATH != _PLAYLISTS_DEFAULT:
        return PLAYLISTS_PATH
    return playlist_store.PLAYLISTS_PATH


def _pl_load() -> dict:
    return playlist_store.load_store(_playlists_path())


def _pl_save(store: dict) -> None:
    playlist_store.save_store(store, _playlists_path())


def _playlist_library_paths() -> set[str]:
    try:
        payload = _library_payload()
    except Exception:  # noqa: BLE001
        return set()
    return {str(t.get("path") or "") for t in (payload.get("tracks") or []) if t.get("path")}


def _playlist_downloading_rids() -> set[str]:
    """活跃任务（queued/running）中处于 pending/resolving/downloading 的 rid 集合。"""
    with JOBS_LOCK:
        jobs = list(JOBS.values())
    out: set[str] = set()
    for job in jobs:
        try:
            if job.status not in ("queued", "running"):
                continue
            snap = job.snapshot()
        except Exception:  # noqa: BLE001
            continue
        for it in snap.get("items") or []:
            if it.get("status") in ("pending", "resolving", "downloading"):
                rid = str(it.get("rid") or "").strip()
                if rid:
                    out.add(rid)
    return out


def _playlist_item_state(item: dict, library_paths: set[str], downloading_rids: set[str]) -> str:
    """四态判定（顺序：downloading → downloaded → missing → pending）。"""
    rid = str(item.get("rid") or "").strip()
    path = str(item.get("path") or "")
    if rid and rid in downloading_rids:
        return "downloading"
    if path:
        return "downloaded" if path in library_paths else "missing"
    return "pending"


def _playlist_state_counts(pl: dict, library_paths: set[str] | None = None,
                           downloading_rids: set[str] | None = None) -> tuple[dict, list[dict]]:
    if library_paths is None:
        library_paths = _playlist_library_paths()
    if downloading_rids is None:
        downloading_rids = _playlist_downloading_rids()
    counts = {"downloaded": 0, "pending": 0, "downloading": 0, "missing": 0}
    out_items: list[dict] = []
    for it in pl.get("items") or []:
        st = _playlist_item_state(it, library_paths, downloading_rids)
        counts[st] += 1
        hl = it.get("has_lossless")
        out_items.append({
            "key": playlist_store.item_key(it),
            "rid": str(it.get("rid") or ""),
            "path": str(it.get("path") or ""),
            "name": str(it.get("name") or ""),
            "artist": str(it.get("artist") or ""),
            "album": str(it.get("album") or ""),
            "duration": int(it.get("duration") or 0),
            "has_lossless": hl if isinstance(hl, bool) else None,
            "state": st,
            "added_at": int(it.get("added_at") or 0),
            "source": str(it.get("source") or "search"),
        })
    return counts, out_items


def _playlist_summary(pl: dict, library_paths: set[str] | None = None,
                      downloading_rids: set[str] | None = None) -> dict:
    counts, _ = _playlist_state_counts(pl, library_paths, downloading_rids)
    sort = pl.get("sort") if isinstance(pl.get("sort"), dict) else {}
    return {
        "id": str(pl.get("id") or ""),
        "name": str(pl.get("name") or ""),
        "count": len(pl.get("items") or []),
        "downloaded": counts["downloaded"],
        "pending": counts["pending"],
        "downloading": counts["downloading"],
        "missing": counts["missing"],
        "created_at": int(pl.get("created_at") or 0),
        "updated_at": int(pl.get("updated_at") or 0),
        "sort": {"mode": str(sort.get("mode") or "added"), "dir": str(sort.get("dir") or "asc")},
    }


def _playlist_detail_obj(pl: dict, library_paths: set[str] | None = None,
                         downloading_rids: set[str] | None = None) -> dict:
    out = _playlist_summary(pl, library_paths, downloading_rids)
    _, items = _playlist_state_counts(pl, library_paths, downloading_rids)
    out["items"] = items
    return out


def _reconcile_playlist_items() -> bool:
    """把 JOBS 里 done/skipped 条目的相对 path 回写到同 rid 的播放列表条目（幂等）。

    调用点：每个播放列表读写接口进入时；_prune_jobs() 淘汰旧任务之前。
    """
    with JOBS_LOCK:
        jobs = list(JOBS.values())
    pairs: list[tuple[str, str]] = []
    for job in jobs:
        try:
            snap = job.snapshot()
        except Exception:  # noqa: BLE001
            continue
        out_root = str(snap.get("out_root") or "")
        for it in snap.get("items") or []:
            if it.get("status") not in ("done", "skipped"):
                continue
            rid = str(it.get("rid") or "").strip()
            p = str(it.get("path") or "")
            if not rid or not p:
                continue
            try:
                rel = os.path.relpath(p, out_root).replace("\\", "/")
            except (TypeError, ValueError):
                continue
            if not rel or rel.startswith("../"):
                continue
            pairs.append((rid, rel))
    if not pairs:
        return False
    try:
        return playlist_store.apply_done_paths(pairs, _playlists_path())
    except Exception:  # noqa: BLE001
        logging.exception("reconcile playlist items failed")
        return False


def _playlist_rid_for_path(rel: str) -> str:
    """按相对路径在播放列表条目里找 rid（给 /api/cover?path= 提供精确匹配线索）。"""
    rel = str(rel or "")
    if not rel:
        return ""
    try:
        with PLAYLISTS_LOCK:
            store = _pl_load()
        for pl in store.get("playlists") or []:
            for it in pl.get("items") or []:
                if str(it.get("path") or "") == rel and str(it.get("rid") or "").strip():
                    return str(it.get("rid")).strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _cover_meta_for_rid(rid: str) -> tuple[str, str, str]:
    """按 rid 从播放列表条目 / 最近任务里找 (name, artist, album)，供远程封面匹配。"""
    rid = str(rid or "").strip()
    if not rid:
        return "", "", ""
    try:
        with PLAYLISTS_LOCK:
            store = _pl_load()
        for pl in store.get("playlists") or []:
            for it in pl.get("items") or []:
                if str(it.get("rid") or "").strip() == rid:
                    return (str(it.get("name") or ""), str(it.get("artist") or ""),
                            str(it.get("album") or ""))
    except Exception:  # noqa: BLE001
        pass
    try:
        with JOBS_LOCK:
            jobs = list(JOBS.values())
        for job in jobs:
            try:
                snap = job.snapshot()
            except Exception:  # noqa: BLE001
                continue
            for it in snap.get("items") or []:
                if str(it.get("rid") or "").strip() == rid:
                    return (str(it.get("title") or ""), str(it.get("artist") or ""), "")
    except Exception:  # noqa: BLE001
        pass
    return "", "", ""


def _playlist_find_or_raise(store: dict, pid: object) -> dict:
    pl = playlist_store.find_playlist(store, pid)
    if pl is None:
        raise playlist_store.PlaylistError("播放列表不存在", 404)
    return pl


def _api_playlists_list() -> dict:
    _reconcile_playlist_items()
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pls = json.loads(json.dumps(store.get("playlists") or [], ensure_ascii=False))
    lib = _playlist_library_paths()
    dl = _playlist_downloading_rids()
    pls.sort(key=lambda p: (int(p.get("created_at") or 0), str(p.get("id") or "")), reverse=True)
    out = [_playlist_summary(p, lib, dl) for p in pls]
    return {"ok": True, "count": len(out), "playlists": out}


def _api_playlist_detail(pid: object) -> dict:
    _reconcile_playlist_items()
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = playlist_store.find_playlist(store, pid)
        if pl is None:
            raise playlist_store.PlaylistError("播放列表不存在", 404)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    lib = _playlist_library_paths()
    dl = _playlist_downloading_rids()
    return {"ok": True, "playlist": _playlist_detail_obj(pl, lib, dl)}


def _api_playlist_create(data: dict) -> dict:
    _reconcile_playlist_items()
    name = playlist_store.validate_name(data.get("name"))
    with PLAYLISTS_LOCK:
        store = _pl_load()
        if len(store.get("playlists") or []) >= playlist_store.MAX_PLAYLISTS:
            raise playlist_store.PlaylistError(
                f"播放列表数量已达上限（{playlist_store.MAX_PLAYLISTS}）")
        pl = playlist_store.new_playlist(name)
        store.setdefault("playlists", []).append(pl)
        _pl_save(store)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    return {"ok": True, "playlist": _playlist_summary(pl)}


def _api_playlist_rename(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    name = playlist_store.validate_name(data.get("name"))
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        if pl.get("name") != name:
            pl["name"] = name
            pl["updated_at"] = int(time.time())
            _pl_save(store)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    return {"ok": True, "playlist": _playlist_summary(pl)}


def _api_playlist_delete(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        store["playlists"] = [p for p in (store.get("playlists") or []) if p.get("id") != pid]
        _pl_save(store)
    return {"ok": True}


def _api_playlist_add(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    items = data.get("items")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        if not isinstance(items, list) or not items:
            raise playlist_store.PlaylistError("items 必须是非空数组")
        valid = _playlist_library_paths()
        added, skipped = playlist_store.add_items(pl, items, valid)
        if added:
            pl["updated_at"] = int(time.time())
            _pl_save(store)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    return {"ok": True, "added": added, "skipped": skipped,
            "playlist": _playlist_summary(pl)}


def _playlist_match_keys(pl: dict, keys: list) -> tuple[list[dict], int]:
    """按 key 精确或 rid 匹配；返回 (保留条目, 移除数)。"""
    want = {str(k).strip() for k in keys if isinstance(k, str) and str(k).strip()}
    kept: list[dict] = []
    removed = 0
    for it in pl.get("items") or []:
        k = playlist_store.item_key(it)
        rid = str(it.get("rid") or "").strip()
        if k in want or (rid and rid in want):
            removed += 1
        else:
            kept.append(it)
    return kept, removed


def _api_playlist_remove(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    keys = data.get("keys")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        if not isinstance(keys, list) or not keys or not all(
                isinstance(k, str) and k.strip() for k in keys):
            raise playlist_store.PlaylistError("keys 必须是非空字符串数组")
        kept, removed = _playlist_match_keys(pl, keys)
        if removed:
            pl["items"] = kept
            pl["updated_at"] = int(time.time())
            _pl_save(store)
        count = len(pl.get("items") or [])
    return {"ok": True, "removed": removed, "count": count}


def _api_playlist_clear(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        removed = len(pl.get("items") or [])
        if removed:
            pl["items"] = []
            pl["updated_at"] = int(time.time())
            _pl_save(store)
    return {"ok": True, "removed": removed}


def _api_playlist_sort(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    mode = str(data.get("mode") or "").strip()
    if mode not in playlist_store.VALID_SORT_MODES:
        raise playlist_store.PlaylistError("不支持的排序方式")
    direction = str(data.get("dir") or "asc").strip().lower()
    if direction not in ("asc", "desc"):
        raise playlist_store.PlaylistError("dir 仅支持 asc 或 desc")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        if mode == "manual":
            pl["sort"] = {"mode": "manual", "dir": "asc"}
        else:
            pl["items"] = playlist_store.sort_items(pl.get("items") or [], mode, direction)
            pl["sort"] = {"mode": mode, "dir": direction}
        pl["updated_at"] = int(time.time())
        _pl_save(store)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    return {"ok": True, "playlist": _playlist_summary(pl)}


def _api_playlist_reorder(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    keys = data.get("keys")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = _playlist_find_or_raise(store, pid)
        if not isinstance(keys, list) or any(not isinstance(k, str) for k in keys):
            raise playlist_store.PlaylistError("keys 必须是当前全部条目 key 的排列")
        cur = [playlist_store.item_key(it) for it in (pl.get("items") or [])]
        if len(keys) != len(cur) or len(set(keys)) != len(keys) or set(keys) != set(cur):
            raise playlist_store.PlaylistError("keys 必须是当前全部条目 key 的排列")
        by_key = {playlist_store.item_key(it): it for it in (pl.get("items") or [])}
        pl["items"] = [by_key[k] for k in keys]
        pl["sort"] = {"mode": "manual", "dir": "asc"}
        pl["updated_at"] = int(time.time())
        _pl_save(store)
    return {"ok": True}


def _api_playlist_download(data: dict) -> dict:
    _reconcile_playlist_items()
    pid = data.get("id")
    with PLAYLISTS_LOCK:
        store = _pl_load()
        pl = playlist_store.find_playlist(store, pid)
        if pl is None:
            raise playlist_store.PlaylistError("播放列表不存在", 404)
        pl = json.loads(json.dumps(pl, ensure_ascii=False))
    lib = _playlist_library_paths()
    dl = _playlist_downloading_rids()
    counts, items = _playlist_state_counts(pl, lib, dl)
    pending = [it for it in items if it["state"] == "pending" and it["rid"]]
    if not pending:
        raise playlist_store.PlaylistError("没有待下载的曲目")
    running = _running_job()
    if running:
        raise playlist_store.PlaylistError(
            f"已有下载任务进行中（{running.title}），请等待完成或先取消",
            409, code="BUSY")
    tracks = [{
        "rid": it["rid"], "name": it["name"], "artist": it["artist"],
        "duration": it["duration"], "has_lossless": it["has_lossless"], "no": i + 1,
    } for i, it in enumerate(pending)]
    album = {"albumid": "", "name": pl["name"], "artist": "", "cover": ""}
    job = Job(album, tracks, quality=_default_quality(), lyric=True, overwrite=False, kind="songs")
    with JOBS_LOCK:
        JOBS[job.id] = job
    _prune_jobs()
    job.start()
    snap = job.snapshot()
    return {
        "ok": True,
        "job": {"id": snap["id"], "kind": snap["kind"], "title": snap["title"],
                "status": snap["status"], "total": snap["total"]},
        "queued": len(pending),
        "skipped": {"downloaded": counts["downloaded"], "downloading": counts["downloading"],
                    "missing": counts["missing"]},
    }


def _parse_byte_range(value: str, size: int) -> tuple[int, int] | None:
    """解析单段 HTTP Range；无 Range 返回 None；非法/越界/多段抛 ValueError。"""
    if not value:
        return None
    text = value.strip()
    if not text.lower().startswith("bytes="):
        raise ValueError("unsupported range unit")
    spec = text[6:].strip()
    if not spec or "," in spec:
        raise ValueError("only a single byte range is supported")
    m = re.fullmatch(r"(\d*)-(\d*)", spec)
    if not m:
        raise ValueError("invalid range")
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        raise ValueError("invalid range")
    if not start_s:
        suffix = int(end_s)
        if suffix <= 0 or size <= 0:
            raise ValueError("invalid suffix range")
        start = max(0, size - suffix)
        end = size - 1
    elif not end_s:
        start = int(start_s)
        end = size - 1
    else:
        start = int(start_s)
        end = int(end_s)
    if size <= 0 or start < 0 or start >= size or end < start:
        raise ValueError("range not satisfiable")
    return start, min(end, size - 1)


def _valid_client_range_syntax(value: str) -> bool:
    """快速校验单段 bytes Range 语法（总长未知时用于在请求上游前拒绝多段/乱码）。"""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (value or "").strip(), re.I)
    return bool(m) and bool(m.group(1) or m.group(2))


def _resolve_static_under(root_dir: Path, raw_rel: str) -> tuple[str, str]:
    """解析 <rel> 到 root_dir 内的静态文件；拒绝穿越与未知类型（/vendor、/ui-v2 共用）。"""
    rel = unquote(raw_rel or "")
    if not rel or "\x00" in rel:
        raise PlayerPathError("缺少静态资源路径")
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise PlayerPathError("非法静态资源路径")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or ":" in p for p in parts):
        raise PlayerPathError("非法静态资源路径")
    root = os.path.abspath(str(root_dir))
    root_real = os.path.realpath(root)
    candidate = os.path.abspath(os.path.join(root, *parts))
    try:
        if os.path.commonpath([os.path.normcase(root), os.path.normcase(candidate)]) != os.path.normcase(root):
            raise PlayerPathError("非法静态资源路径")
        candidate_real = os.path.realpath(candidate)
        if os.path.commonpath([os.path.normcase(root_real), os.path.normcase(candidate_real)]) != os.path.normcase(root_real):
            raise PlayerPathError("非法静态资源路径")
    except ValueError as e:
        raise PlayerPathError("非法静态资源路径") from e
    ext = os.path.splitext(candidate)[1].lower()
    if not ext and parts[-1] == "LICENSE":
        return candidate, "text/plain; charset=utf-8"
    if ext not in VENDOR_MIME:
        raise PlayerPathError("不支持的静态资源类型")
    return candidate, VENDOR_MIME[ext]


def _resolve_vendor_file(raw_rel: str) -> tuple[str, str]:
    """解析 /vendor/<rel> 到 WEB_DIR/vendor 内的静态文件；拒绝穿越与未知类型。"""
    return _resolve_static_under(VENDOR_DIR, raw_rel)


def _resolve_ui_v2_file(raw_rel: str) -> tuple[str, str]:
    """解析 /ui-v2/<rel> 到 WEB_DIR/ui-v2 内的静态文件（UI v2 设计资产）。"""
    return _resolve_static_under(UI_V2_DIR, raw_rel)


def _resolve_stream_target(rid: str, quality: str) -> tuple[dict, str]:
    """解析在线试听目标（不落盘、不建 Job）；返回 (kuwo 解析结果, 规范化 Content-Type)。"""
    info = kuwo.resolve_track_url(rid, quality)
    if not isinstance(info, dict):
        raise KuwoError("no download url")
    url = str(info.get("url") or "").strip()
    if not url:
        raise KuwoError("no download url")
    fmt = str(info.get("format") or "").lower().strip()
    ctype = AUDIO_MIME.get(fmt, "audio/mpeg")
    info = dict(info)
    info["url"] = url
    info["format"] = fmt or ("mp3" if ctype == "audio/mpeg" else "")
    return info, ctype


def _open_stream_upstream(url: str, range_header: str = ""):
    """打开上游音频流（供 /api/stream 代理；测试可 monkeypatch 此函数）。"""
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if range_header:
        headers["Range"] = range_header
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=ONLINE_STREAM_TIMEOUT)


def _content_range_total(value: str) -> int | None:
    m = re.search(r"/(\d+)\s*$", value or "")
    return int(m.group(1)) if m else None


def _probe_stream_total(url: str) -> int | None:
    """上游 416 常不带 Content-Range；用 1 字节探测拿总长，仅用于 416 响应头。"""
    try:
        probe = _open_stream_upstream(url, "bytes=0-0")
        try:
            return _content_range_total(str(probe.headers.get("Content-Range") or ""))
        finally:
            try:
                probe.close()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None


def _stream_error_message(e: Exception) -> str:
    """在线试听错误对外文案：不暴露上游直链、原始响应或堆栈。"""
    msg = str(e).lower()
    if "no download url" in msg or "placeholder" in msg or "260839262" in msg:
        return "无法解析试听地址（可能无版权或需付费）"
    if isinstance(e, urllib.error.HTTPError):
        return f"在线试听上游返回 HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return "在线试听上游连接失败"
    if "timed out" in msg or "timeout" in msg:
        return "在线试听上游超时"
    return "在线试听服务暂时不可用"


# ---------------------------------------------------------------------------
# AI assistant (v1.4.0): config, sessions, SSE, tool loop, upstream client
# ---------------------------------------------------------------------------

ASSISTANT_MAX_MESSAGE = 4000
ASSISTANT_MAX_BODY = 64 * 1024
ASSISTANT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
ASSISTANT_TOOL_NAMES = (
    "search_music", "search_album", "search_lyric",
    "download_song", "download_album", "get_job_status",
)
ASSISTANT_CUES = ("idle", "listening", "thinking", "searching", "working",
                  "happy", "surprised", "error", "shy")
ASSISTANT_MAX_HISTORY_MESSAGES = 40
ASSISTANT_MAX_HISTORY_CHARS = 60000
ASSISTANT_SESSION_TTL = 30 * 60
ASSISTANT_MAX_SESSIONS = 32
ASSISTANT_TOOL_CONTENT_MAX = 3500
ASSISTANT_DOWNLOAD_MAX = 20
ASSISTANT_SYSTEM_PROMPT = (
    "你是「无限音乐下载器（Infinity Music Downloader）」界面内置的 AI 助手。"
    "你只能通过提供的工具操作软件：search_music 搜歌曲、search_album 搜专辑、search_lyric 按歌词找歌、"
    "download_song 下载单曲、download_album 下载专辑、get_job_status 查询下载任务。"
    "不要编造歌名、歌手、rid、下载结果或任务状态；工具没有返回的信息就如实说明。"
    "用户只给出模糊需求（例如「帮我搜一些 xx 风格的歌」「有没有周杰伦的歌」）时，先用 search_music 或 search_album 搜索，"
    "再把候选歌名、歌手、时长、rid 列给用户选择。"
    "创建下载任务前必须用户已经明确表达下载意图（或你在上一轮已说明将下载哪些并得到用户同意）；"
    "单次 download_song / download_album 最多 20 首；下载整张专辑必须是用户明确说了「整张/全部」。"
    "下载任务创建后用 get_job_status 查询一次并如实汇报（任务可能仍在排队或下载中，不要谎称已完成）。"
    "已有任务在跑时创建新任务会返回 BUSY，要如实告知用户等待完成或先取消。"
    "回复使用简洁中文，优先列出歌名/歌手/时长/rid，默认不超过 120 字。"
    "正文之外可用 <mood>happy</mood>、<mood>shy</mood>、<mood>surprised</mood>、<mood>thinking</mood> 这类情绪标签表达情绪（可选，不要写在别的标签里）。"
    "你现在还能操作「播放列表」：list_playlists / get_playlist / create_playlist / add_to_playlist / "
    "remove_from_playlist / rename_playlist / delete_playlist / download_playlist。"
    "删列表、清空/移除条目、批量下载这些工具调用后系统会先向用户弹确认，工具结果返回 cancelled 表示用户取消或超时——"
    "如实告知并停止该动作，不要重试；删列表/清空/移除只影响列表数据，不会删除已下载的本地文件，回复里别吓用户。"
    "「下载整张专辑」和「批量下载播放列表」是两回事：download_song/download_album 仍有 20 首上限，"
    "download_playlist 没有 20 首上限（会自动跳过已下载/下载中）。"
    "用户说「把刚才那些建个列表」时用 create_playlist 一次带 items，不要一首一首加；"
    "不确定列表名对应哪个列表时先 list_playlists/get_playlist 问清楚。"
)

ASSISTANT_TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search_music",
            "description": "按歌名或歌手搜索单曲，返回候选歌曲（rid、歌名、歌手、专辑、时长、是否有无损）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "歌名或歌手关键词"},
                    "page": {"type": "integer", "description": "页码，默认 1", "minimum": 1},
                    "size": {"type": "integer", "description": "返回数量 1-20，默认 12", "minimum": 1, "maximum": 20},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_album",
            "description": "按专辑名或歌手搜索专辑，返回候选专辑（albumid、专辑名、歌手、发行日期、曲目数）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "专辑名或歌手关键词"},
                    "page": {"type": "integer", "description": "页码，默认 1", "minimum": 1},
                    "size": {"type": "integer", "description": "返回数量 1-20，默认 12", "minimum": 1, "maximum": 20},
                },
                "required": ["keyword"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_lyric",
            "description": "按歌词片段（可加歌名或歌手提示）搜歌名，返回匹配歌曲（rid、歌名、歌手、命中歌词行）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string", "description": "歌词片段或歌词加歌名/歌手"},
                    "limit": {"type": "integer", "description": "返回数量 1-20，默认 10", "minimum": 1, "maximum": 20},
                },
                "required": ["q"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "download_song",
            "description": "创建单曲下载任务（最高音质、带歌词、不覆盖已存在文件）。同一时间只能有一个下载任务。",
            "parameters": {
                "type": "object",
                "properties": {
                    "rid": {"type": "string", "description": "歌曲 rid（来自搜索结果）"},
                    "name": {"type": "string", "description": "歌名（可选）"},
                    "artist": {"type": "string", "description": "歌手（可选）"},
                },
                "required": ["rid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "download_album",
            "description": "创建专辑下载任务。默认整张专辑；给了 rids 只下载这些曲目（最多 20 首）；整张超过 20 首会失败，需要让用户确认后分批。",
            "parameters": {
                "type": "object",
                "properties": {
                    "albumid": {"type": "string", "description": "专辑 albumid（来自搜索结果）"},
                    "name": {"type": "string", "description": "专辑名（可选）"},
                    "artist": {"type": "string", "description": "歌手（可选）"},
                    "rids": {"type": "array", "items": {"type": "string"}, "description": "可选：只下载这些 rid 的曲目"},
                },
                "required": ["albumid"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_status",
            "description": "查询下载任务状态。不传 id 返回最近任务摘要；传 id 返回该任务进度。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "任务 id（可选）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_playlists",
            "description": "列出所有播放列表的摘要（id、名称、曲目数、已下载/待下载数）。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_playlist",
            "description": "查看一个播放列表的详情（id、各状态计数、前 30 条 key/rid/name/artist/state）。可传 id；只传 name 时精确匹配，0 个或多个同名会返回 ok:false 并列出候选。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "播放列表 id（可选）"},
                    "name": {"type": "string", "description": "播放列表名称（可选，与 id 二选一）"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_playlist",
            "description": "新建一个播放列表，可同时带上 items（最多 500 条；条目至少要有 rid）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "列表名（1–40 字）"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "rid": {"type": "string"},
                                "name": {"type": "string"},
                                "artist": {"type": "string"},
                                "album": {"type": "string"},
                                "duration": {"type": "integer"},
                                "has_lossless": {"type": "boolean"},
                            },
                            "required": ["rid"],
                        },
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_playlist",
            "description": "向播放列表添加曲目（1–50 条，按 key 去重）。playlist_id 优先，否则按 name 唯一匹配；返回 added / skipped。",
            "parameters": {
                "type": "object",
                "properties": {
                    "playlist_id": {"type": "string", "description": "播放列表 id"},
                    "name": {"type": "string", "description": "播放列表名称（playlist_id 未给时使用）"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "rid": {"type": "string"},
                                "name": {"type": "string"},
                                "artist": {"type": "string"},
                                "album": {"type": "string"},
                                "duration": {"type": "integer"},
                                "has_lossless": {"type": "boolean"},
                            },
                            "required": ["rid"],
                        },
                    },
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_from_playlist",
            "description": "从播放列表移除指定条目（keys 按 key 或 rid 匹配）或 all:true 清空整个列表（清空不是删列表）。执行前会向用户弹确认。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "播放列表 id"},
                    "keys": {"type": "array", "items": {"type": "string"}, "description": "要移除的 key 或 rid"},
                    "all": {"type": "boolean", "description": "true=清空整个列表（不是删列表）"},
                },
                "required": ["id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_playlist",
            "description": "重命名一个播放列表（名称 1–40 字）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "播放列表 id"},
                    "name": {"type": "string", "description": "新名称"},
                },
                "required": ["id", "name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_playlist",
            "description": "删除一个播放列表（只删列表数据，不会删除已下载的本地音频文件）。执行前会向用户弹确认。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "播放列表 id"},
                },
                "required": ["id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "download_playlist",
            "description": "批量下载整个播放列表：把待下载曲目建成 1 个 kind=songs 的下载任务（无 20 首上限，自动跳过已下载/下载中）。执行前会向用户弹确认。",
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "播放列表 id"},
                },
                "required": ["id"],
            },
        },
    },
]
ASSISTANT_TOOL_NAMES = tuple(s["function"]["name"] for s in ASSISTANT_TOOL_SPECS)


class AssistantUpstreamError(Exception):
    """上游调用失败（已在内部完成脱敏）；code 对应 SSE error.code。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = _sanitize_error_text(message, _current_key()) or "上游服务异常"


_ASSISTANT_KEY: str = ""


def _current_key() -> str:
    return _ASSISTANT_KEY


def _sanitize_error_text(text: object, key: str = "") -> str:
    """错误文案脱敏：去 key、去 URL、去本机绝对路径、压成单行。"""
    s = str(text or "")
    k = (key or _ASSISTANT_KEY or "").strip()
    if k:
        s = s.replace(k, "***")
    s = re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s\"'<>]+", "[url]", s)
    s = re.sub(r"(?i)\b(?:[A-Za-z]:\\|\\\\)[^\s\"'<>]+", "[path]", s)
    s = re.sub(r"/(?:home|Users|tmp|var|etc|opt|root|mnt)/[^\s\"'<>]*", "[path]", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _sanitize_args(args: object) -> dict:
    """tool_call.args 下发前脱敏：只保留基础类型，串值过脱敏，限制长度。"""
    out: dict = {}
    if not isinstance(args, dict):
        return out
    for k, v in args.items():
        name = str(k)[:40]
        if isinstance(v, (bool, int, float)):
            out[name] = v
        elif isinstance(v, str):
            val = v.strip()
            if len(val) > 120:
                val = val[:120]
            out[name] = _sanitize_error_text(val) if ("://" in val or re.search(r"[A-Za-z]:\\", val)) else val
        elif isinstance(v, list):
            out[name] = [_sanitize_error_text(str(x)[:80]) for x in v[:20]]
        else:
            out[name] = str(v)[:80]
    return out


def _clip_text(s: str, n: int) -> str:
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def _assistant_base_url(raw: object) -> tuple[str | None, str]:
    """校验并规范 base_url；返回 (规范化值, 错误信息)。"""
    if not isinstance(raw, str):
        return None, "Base URL 必须是字符串"
    val = raw.strip().rstrip("/")
    if not val:
        return "", ""
    if len(val) > 500:
        return None, "Base URL 过长"
    parsed = urlparse(val)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None, "Base URL 必须是 http/https 地址"
    if any(ch in val for ch in (" ", "\r", "\n", "\t")):
        return None, "Base URL 不能包含空白"
    return val, ""


def _assistant_config_public(cfg: dict | None = None) -> dict:
    c = cfg if cfg is not None else _assistant_cfg()
    base_url = str(c.get("base_url") or "")
    model = str(c.get("model") or "")
    has_key = bool(str(c.get("api_key") or "").strip())
    return {
        "ok": True,
        "configured": bool(base_url and model and has_key),
        "base_url": base_url,
        "model": model,
        "has_key": has_key,
    }


def _assistant_endpoint(base_url: str, suffix: str) -> str:
    """拼接上游路径：若 base_url 已带 /v1 且 suffix 以 /v1 开头则不重复。"""
    base = base_url.rstrip("/")
    if base.endswith("/v1") and suffix.startswith("/v1/"):
        return base + suffix[3:]
    return base + suffix


# -- session history -------------------------------------------------------

class AssistantSessionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._busy: set[str] = set()

    def claim(self, sid: str) -> bool:
        with self._lock:
            if sid in self._busy:
                return False
            self._busy.add(sid)
            self._touch_locked(sid)
            return True

    def release(self, sid: str) -> None:
        with self._lock:
            self._busy.discard(sid)

    def _touch_locked(self, sid: str) -> dict:
        now = time.time()
        # prune expired
        for k in list(self._sessions.keys()):
            s = self._sessions[k]
            if k not in self._busy and now - s["last"] > ASSISTANT_SESSION_TTL:
                self._sessions.pop(k, None)
        sess = self._sessions.get(sid)
        if sess is None:
            if len(self._sessions) >= ASSISTANT_MAX_SESSIONS:
                # LRU: evict oldest idle session
                idle = sorted((k for k in self._sessions if k not in self._busy),
                              key=lambda k: self._sessions[k]["last"])
                for k in idle[: max(1, len(self._sessions) - ASSISTANT_MAX_SESSIONS + 1)]:
                    self._sessions.pop(k, None)
            sess = {"messages": [], "last": now}
            self._sessions[sid] = sess
        sess["last"] = now
        return sess

    def get_messages(self, sid: str) -> list[dict]:
        with self._lock:
            sess = self._touch_locked(sid)
            return [dict(m) for m in sess["messages"]]

    def set_messages(self, sid: str, messages: list[dict]) -> None:
        with self._lock:
            sess = self._touch_locked(sid)
            sess["messages"] = self._trim(messages)
            sess["last"] = time.time()

    def reset(self, sid: str) -> None:
        with self._lock:
            self._sessions.pop(sid, None)

    def clear_all(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._busy.clear()

    @staticmethod
    def _trim(messages: list[dict]) -> list[dict]:
        """保留 system + 最近的 user/assistant/tool，消息数 ≤ 40、总字符 ≤ ~60k。"""
        out = list(messages)
        # drop oldest until limits satisfied, but never drop leading system

        def total_chars(ms: list[dict]) -> int:
            n = 0
            for m in ms:
                n += len(str(m.get("content") or ""))
                tc = m.get("tool_calls")
                if isinstance(tc, list):
                    for c in tc:
                        try:
                            n += len(json.dumps(c, ensure_ascii=False))
                        except Exception:  # noqa: BLE001
                            n += 64
            return n

        while len(out) > ASSISTANT_MAX_HISTORY_MESSAGES or total_chars(out) > ASSISTANT_MAX_HISTORY_CHARS:
            if len(out) <= 1:
                break
            idx = 0
            if out and out[0].get("role") == "system":
                idx = 1
            if idx >= len(out):
                break
            out.pop(idx)
        return out


ASSISTANT_SESSIONS = AssistantSessionStore()


# -- mood tag stripping ----------------------------------------------------

class MoodStripper:
    """逐字符状态机：从 delta 流里剥离 <mood>xx</mood>（可能跨 chunk 拆分），产出正文与 cue。

    cue 可以是 "open"（看到 <mood>，开始缓存）、"close"（</mood> 结束，返回 tag）或 None。
    """

    OPEN = "<mood>"
    CLOSE = "</mood>"

    def __init__(self) -> None:
        self._buf = ""
        self._mode = "text"  # text | tag | mood
        self._mood = ""

    def feed(self, chunk: str) -> list[tuple[str, object]]:
        out: list[tuple[str, object]] = []
        text = self._buf + (chunk or "")
        self._buf = ""
        i = 0
        n = len(text)
        while i < n:
            ch = text[i]
            if self._mode == "text":
                if ch == "<":
                    # peek if it can be a prefix of <mood> or </mood>
                    rest = text[i:]
                    if self.OPEN.startswith(rest) or self.CLOSE.startswith(rest):
                        # could be tag start; buffer
                        self._buf = rest
                        break
                    if rest.startswith(self.OPEN):
                        self._mode = "mood"
                        self._mood = ""
                        out.append(("open", None))
                        i += len(self.OPEN)
                        continue
                    if rest.startswith(self.CLOSE):
                        # stray close: drop
                        i += len(self.CLOSE)
                        continue
                    out.append(("text", ch))
                    i += 1
                    continue
                out.append(("text", ch))
                i += 1
                continue
            if self._mode == "mood":
                rest = text[i:]
                if rest.startswith(self.CLOSE):
                    cue = self._mood.strip().lower()
                    out.append(("close", cue))
                    self._mode = "text"
                    self._mood = ""
                    i += len(self.CLOSE)
                    continue
                if self.CLOSE.startswith(rest):
                    self._buf = rest
                    break
                if ch == "<":
                    if self.OPEN.startswith(rest) or self.CLOSE.startswith(rest):
                        self._buf = rest
                        break
                self._mood += ch
                if len(self._mood) > 24:
                    # too long: flush as plain text (not a mood tag)
                    out.append(("text", self.OPEN + self._mood))
                    self._mood = ""
                    self._mode = "text"
                i += 1
                continue
        return out

    def flush(self) -> list[tuple[str, object]]:
        out: list[tuple[str, object]] = []
        buf, self._buf = self._buf, ""
        if self._mode == "mood":
            out.append(("text", self.OPEN + self._mood + buf))
        elif buf:
            out.append(("text", buf))
        self._mode = "text"
        self._mood = ""
        return out


# -- upstream client -------------------------------------------------------

def _assistant_open_upstream(url: str, api_key: str, body: dict, timeout: float):
    """POST 上游（测试可 monkeypatch）。返回可读取的 response 对象。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
        "User-Agent": "InfinityMusicDownloader/" + APP_VERSION,
    })
    return urllib.request.urlopen(req, timeout=timeout)


def _assistant_open_models(url: str, api_key: str, timeout: float = 20):
    req = urllib.request.Request(url, method="GET", headers={
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "InfinityMusicDownloader/" + APP_VERSION,
    })
    return urllib.request.urlopen(req, timeout=timeout)


def _map_upstream_http_error(e: urllib.error.HTTPError, key: str) -> AssistantUpstreamError:
    code = int(getattr(e, "code", 0) or 0)
    detail = ""
    try:
        raw = e.read()
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    detail = str(err.get("message") or "")
                elif isinstance(err, str):
                    detail = err
                if not detail:
                    detail = str(payload.get("message") or "")
        except Exception:  # noqa: BLE001
            detail = ""
    except Exception:  # noqa: BLE001
        detail = ""
    detail = _sanitize_error_text(detail, key)[:100]
    if code in (401, 403):
        return AssistantUpstreamError("AUTH", "API Key 无效或无权限")
    if code == 429:
        return AssistantUpstreamError("RATE_LIMIT", "上游请求过于频繁，请稍后再试")
    if code >= 500:
        return AssistantUpstreamError("UPSTREAM", f"上游服务异常（HTTP {code}）" + (f"：{detail}" if detail else ""))
    return AssistantUpstreamError("UPSTREAM", f"上游返回错误（HTTP {code}）" + (f"：{detail}" if detail else ""))


def _map_upstream_exception(e: Exception, key: str) -> AssistantUpstreamError:
    if isinstance(e, AssistantUpstreamError):
        return e
    if isinstance(e, urllib.error.HTTPError):
        return _map_upstream_http_error(e, key)
    reason = getattr(e, "reason", None)
    text = str(reason if reason is not None else e)
    low = text.lower()
    if isinstance(e, (TimeoutError, socket.timeout)) or "timed out" in low or "timeout" in low:
        return AssistantUpstreamError("TIMEOUT", "上游请求超时，请稍后重试")
    return AssistantUpstreamError("UPSTREAM", "无法连接上游服务，请检查 Base URL 与网络")


def _parse_json_completion(payload: dict) -> tuple[str, list[dict], str]:
    """把非流式 JSON 响应转成 (content, tool_calls, finish_reason)。"""
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if not isinstance(choices, list) or not choices:
        return "", [], ""
    c0 = choices[0] if isinstance(choices[0], dict) else {}
    msg = c0.get("message") if isinstance(c0.get("message"), dict) else {}
    content = str(msg.get("content") or "")
    calls: list[dict] = []
    tcs = msg.get("tool_calls")
    if isinstance(tcs, list):
        for i, tc in enumerate(tcs):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            calls.append({
                "index": i,
                "id": str(tc.get("id") or f"call_{i}"),
                "name": str(fn.get("name") or ""),
                "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str) else json.dumps(fn.get("arguments") or {}, ensure_ascii=False),
            })
    finish = str(c0.get("finish_reason") or ("tool_calls" if calls else "stop"))
    return content, calls, finish


def _parse_tool_args(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


# -- tool execution --------------------------------------------------------

def _tool_summary_count(items: list, unit: str) -> tuple[str, int]:
    n = len(items)
    return f"找到 {n} {unit}" if n else f"没有找到{unit}", n


def _job_digest(snap: dict) -> dict:
    counts = snap.get("counts") if isinstance(snap.get("counts"), dict) else {}
    return {
        "id": snap.get("id"),
        "kind": snap.get("kind"),
        "title": snap.get("title"),
        "status": snap.get("status"),
        "done": counts.get("done", 0),
        "skipped": counts.get("skipped", 0),
        "failed": counts.get("failed", 0),
        "total": snap.get("total", 0),
        "progress": snap.get("progress", 0),
    }


def _create_job_from_tool(kind: str, album: dict, tracks: list[dict], title: str = "") -> tuple[dict | None, str]:
    """与 POST /api/job 同一套创建逻辑（不入 HTTP 循环）。返回 (job_snapshot, error)。"""
    running = _running_job()
    if running:
        return None, "已有下载任务在跑，请等待完成或取消后再试"
    try:
        job = Job(album, tracks, quality="auto", lyric=True, overwrite=False, kind=kind, title=title)
    except Exception as e:  # noqa: BLE001
        return None, f"创建任务失败：{e}"
    with JOBS_LOCK:
        JOBS[job.id] = job
    _prune_jobs()
    job.start()
    return job.snapshot(), ""


def _execute_tool(name: str, args: dict) -> dict:
    """执行工具；返回 {ok, summary, error?, count?, content(给模型的字符串)}。"""
    try:
        if name == "search_music":
            keyword = str(args.get("keyword") or "").strip()
            if not keyword:
                return {"ok": False, "error": "缺少关键词"}
            page = max(1, int(args.get("page") or 1))
            size = min(20, max(1, int(args.get("size") or 12)))
            songs = kuwo.search_music(keyword, page, size)
            items = [_song_public(s) for s in songs]
            n = len(items)
            summary = f"找到 {n} 首" if n else "没有找到歌曲"
            top = [{"rid": x["rid"], "name": x["name"], "artist": x["artist"], "album": x["album"],
                    "duration": x["duration"], "has_lossless": x["has_lossless"]} for x in items[:8]]
            return {"ok": True, "summary": summary, "count": n, "content": json.dumps(
                {"ok": True, "count": n, "songs": top, "note": "只列出前 8 条" if n > 8 else ""},
                ensure_ascii=False)}
        if name == "search_album":
            keyword = str(args.get("keyword") or "").strip()
            if not keyword:
                return {"ok": False, "error": "缺少关键词"}
            page = max(1, int(args.get("page") or 1))
            size = min(20, max(1, int(args.get("size") or 12)))
            albums = [a.brief() for a in kuwo.search_album(keyword, page, size)]
            n = len(albums)
            summary = f"找到 {n} 张专辑" if n else "没有找到专辑"
            top = [{"albumid": a.get("albumid"), "name": a.get("name"), "artist": a.get("artist"),
                    "releaseDate": a.get("pub") or a.get("releaseDate") or "",
                    "trackCount": a.get("track_count") if a.get("track_count") is not None else a.get("trackCount")}
                   for a in albums[:8]]
            return {"ok": True, "summary": summary, "count": n, "content": json.dumps(
                {"ok": True, "count": n, "albums": top, "note": "只列出前 8 条" if n > 8 else ""},
                ensure_ascii=False)}
        if name == "search_lyric":
            q = str(args.get("q") or "").strip()
            if not q:
                return {"ok": False, "error": "缺少歌词片段"}
            limit = min(20, max(1, int(args.get("limit") or 10)))
            items = [_lyric_public(x) for x in kuwo.search_lyric(q, limit)]
            n = len(items)
            summary = f"匹配 {n} 首" if n else "没有找到匹配歌词的歌曲"
            top = [{"rid": x["rid"], "name": x["name"], "artist": x["artist"], "album": x["album"],
                    "duration": x["duration"], "has_lossless": x["has_lossless"]} for x in items[:8]]
            return {"ok": True, "summary": summary, "count": n, "content": json.dumps(
                {"ok": True, "count": n, "songs": top, "note": "只列出前 8 条" if n > 8 else ""},
                ensure_ascii=False)}
        if name == "download_song":
            rid = str(args.get("rid") or "").strip()
            if not rid:
                return {"ok": False, "error": "缺少 rid"}
            name_v = str(args.get("name") or "").strip()
            artist_v = str(args.get("artist") or "").strip()
            track = {"rid": rid, "name": name_v, "artist": artist_v, "duration": 0, "has_lossless": None}
            album = {"albumid": "", "name": name_v or rid, "artist": artist_v, "cover": ""}
            snap, err = _create_job_from_tool("song", album, [track])
            if snap is None:
                return {"ok": False, "error": err[:120]}
            summary = f"已创建下载任务：{name_v or rid}"[:60]
            return {"ok": True, "summary": summary, "count": 1, "content": json.dumps(
                {"ok": True, "job": _job_digest(snap)}, ensure_ascii=False)}
        if name == "download_album":
            albumid = str(args.get("albumid") or "").strip()
            if not albumid:
                return {"ok": False, "error": "缺少 albumid"}
            album_obj, tracks = kuwo.get_album(albumid)
            tlist = [t.brief() for t in tracks]
            if not tlist:
                return {"ok": False, "error": "专辑没有可下载的曲目"}
            rids = args.get("rids")
            if isinstance(rids, list) and rids:
                want = [str(x).strip() for x in rids if str(x).strip()]
                known = {str(t.get("rid")) for t in tlist}
                bad = [x for x in want if x not in known]
                if bad:
                    return {"ok": False, "error": "rids 中有曲目不属于该专辑"}
                tlist = [t for t in tlist if str(t.get("rid")) in set(want)]
            if len(tlist) > ASSISTANT_DOWNLOAD_MAX:
                return {"ok": False, "error": f"专辑共 {len(tlist)} 首，超过单次 20 首上限；请让用户确认后分批下载或取消"}
            album_brief = album_obj.brief()
            album = {
                "albumid": str(album_brief.get("albumid") or albumid),
                "name": str(args.get("name") or album_brief.get("name") or "未知专辑"),
                "artist": str(args.get("artist") or album_brief.get("artist") or ""),
                "cover": str(album_brief.get("cover") or ""),
            }
            snap, err = _create_job_from_tool("album", album, tlist)
            if snap is None:
                return {"ok": False, "error": err[:120]}
            summary = f"已创建专辑任务：{album['name']}（{len(tlist)} 首）"[:60]
            return {"ok": True, "summary": summary, "count": len(tlist), "content": json.dumps(
                {"ok": True, "job": _job_digest(snap)}, ensure_ascii=False)}
        if name == "get_job_status":
            jid = str(args.get("id") or "").strip()
            if jid:
                with JOBS_LOCK:
                    job = JOBS.get(jid)
                if not job:
                    return {"ok": False, "error": "任务不存在（可能已完成并被清理或服务已重启）"}
                snap = job.snapshot()
                counts = snap.get("counts", {})
                done = counts.get("done", 0) + counts.get("skipped", 0)
                total = snap.get("total", 0)
                if snap.get("status") == "running":
                    summary = f"任务进行中 {done}/{total}"
                elif snap.get("status") == "queued":
                    summary = f"任务排队中 0/{total}"
                elif snap.get("status") == "completed":
                    summary = f"任务已完成 {done}/{total}"
                elif snap.get("status") == "cancelled":
                    summary = f"任务已取消 {done}/{total}"
                else:
                    summary = f"任务状态 {snap.get('status')} {done}/{total}"
                return {"ok": True, "summary": summary[:60], "count": total, "content": json.dumps(
                    {"ok": True, "job": _job_digest(snap)}, ensure_ascii=False)}
            with JOBS_LOCK:
                jobs = list(JOBS.values())
            jobs.sort(key=lambda j: j.created, reverse=True)
            snaps = [j.snapshot() for j in jobs[:12]]
            active = [s for s in snaps if s.get("status") in ("queued", "running")]
            if active:
                a = active[0]
                counts = a.get("counts", {})
                done = counts.get("done", 0) + counts.get("skipped", 0)
                summary = f"任务进行中 {done}/{a.get('total', 0)}"
            else:
                summary = "队列空闲"
            return {"ok": True, "summary": summary, "count": len(snaps), "content": json.dumps(
                {"ok": True, "active": bool(active), "jobs": [_job_digest(s) for s in snaps[:6]]},
                ensure_ascii=False)}
        if name == "list_playlists":
            data = _api_playlists_list()
            brief = [{"id": p["id"], "name": p["name"], "count": p["count"],
                      "downloaded": p["downloaded"], "pending": p["pending"]}
                     for p in data["playlists"]]
            summary = f"共 {len(brief)} 个播放列表" if brief else "还没有播放列表"
            return {"ok": True, "summary": summary[:60], "count": len(brief),
                    "content": json.dumps({"ok": True, "playlists": brief}, ensure_ascii=False)}
        if name == "get_playlist":
            pid = str(args.get("id") or "").strip()
            nm = str(args.get("name") or "").strip()
            if not pid and not nm:
                return {"ok": False, "error": "缺少播放列表 id 或 name"}
            if not pid:
                data = _api_playlists_list()
                matches = [p for p in data["playlists"] if p["name"] == nm]
                if not matches:
                    return {"ok": False, "error": f"没有名为 {nm} 的播放列表"}
                if len(matches) > 1:
                    cand = [{"id": p["id"], "name": p["name"], "count": p["count"]} for p in matches]
                    return {"ok": False, "error": "存在多个同名播放列表，请用 id 指定："
                                                  + json.dumps(cand, ensure_ascii=False)}
                pid = matches[0]["id"]
            try:
                data = _api_playlist_detail(pid)
            except playlist_store.PlaylistError as e:
                return {"ok": False, "error": e.message}
            p = data["playlist"]
            items = [{"key": it["key"], "rid": it["rid"], "name": it["name"],
                      "artist": it["artist"], "state": it["state"]} for it in p["items"][:30]]
            out = {"ok": True, "id": p["id"], "name": p["name"], "count": p["count"],
                   "downloaded": p["downloaded"], "pending": p["pending"],
                   "downloading": p["downloading"], "missing": p["missing"],
                   "items": items, "truncated": p["count"] > 30}
            summary = f"《{p['name']}》共 {p['count']} 首（已下载 {p['downloaded']}，待下载 {p['pending']}）"
            return {"ok": True, "summary": summary[:60], "count": p["count"],
                    "content": json.dumps(out, ensure_ascii=False)}
        if name == "create_playlist":
            try:
                nm2 = playlist_store.validate_name(args.get("name"))
            except playlist_store.PlaylistError as e:
                return {"ok": False, "error": e.message}
            raw_items = args.get("items")
            if raw_items is not None and not isinstance(raw_items, list):
                return {"ok": False, "error": "items 必须是数组"}
            with PLAYLISTS_LOCK:
                store = _pl_load()
                if len(store.get("playlists") or []) >= playlist_store.MAX_PLAYLISTS:
                    return {"ok": False,
                            "error": f"播放列表数量已达上限（{playlist_store.MAX_PLAYLISTS}）"}
                pl = playlist_store.new_playlist(nm2)
                added = 0
                skipped: list = []
                if raw_items:
                    valid = _playlist_library_paths()
                    added, skipped = playlist_store.add_items(pl, raw_items, valid)
                store.setdefault("playlists", []).append(pl)
                _pl_save(store)
                pl = json.loads(json.dumps(pl, ensure_ascii=False))
            out = {"ok": True, "id": pl["id"], "name": pl["name"], "count": len(pl["items"]),
                   "added": added, "skipped": skipped}
            summary = f"已创建播放列表《{pl['name']}》（{len(pl['items'])} 首）"
            return {"ok": True, "summary": summary[:60], "count": len(pl["items"]),
                    "content": json.dumps(out, ensure_ascii=False)}
        if name == "add_to_playlist":
            pid = str(args.get("playlist_id") or "").strip()
            nm = str(args.get("name") or "").strip()
            raw_items = args.get("items")
            if not isinstance(raw_items, list) or not raw_items:
                return {"ok": False, "error": "items 不能为空"}
            if len(raw_items) > 50:
                return {"ok": False, "error": "单次最多添加 50 首"}
            with PLAYLISTS_LOCK:
                store = _pl_load()
                if pid:
                    pl = playlist_store.find_playlist(store, pid)
                    if pl is None:
                        return {"ok": False, "error": "播放列表不存在"}
                elif nm:
                    matches = [p for p in (store.get("playlists") or []) if p.get("name") == nm]
                    if not matches:
                        return {"ok": False, "error": f"没有名为 {nm} 的播放列表"}
                    if len(matches) > 1:
                        cand = [{"id": p["id"], "name": p["name"], "count": len(p.get("items") or [])}
                                for p in matches]
                        return {"ok": False, "error": "存在多个同名播放列表，请用 playlist_id 指定："
                                                      + json.dumps(cand, ensure_ascii=False)}
                    pl = matches[0]
                else:
                    return {"ok": False, "error": "缺少 playlist_id 或 name"}
                valid = _playlist_library_paths()
                added, skipped = playlist_store.add_items(pl, raw_items, valid)
                if added:
                    pl["updated_at"] = int(time.time())
                    _pl_save(store)
                pl_id, pl_name, total = pl.get("id"), pl.get("name"), len(pl.get("items") or [])
            out = {"ok": True, "playlist_id": pl_id, "name": pl_name, "added": added,
                   "skipped": skipped, "count": total}
            summary = f"已加入《{pl_name}》{added} 首" if added else f"已在《{pl_name}》中"
            return {"ok": True, "summary": summary[:60], "count": added,
                    "content": json.dumps(out, ensure_ascii=False)}
        if name == "remove_from_playlist":
            pid = str(args.get("id") or "").strip()
            keys = args.get("keys")
            all_flag = args.get("all") is True
            if not all_flag and (not isinstance(keys, list) or not keys):
                return {"ok": False, "error": "keys 与 all 至少给一个"}
            with PLAYLISTS_LOCK:
                store = _pl_load()
                pl = playlist_store.find_playlist(store, pid)
                if pl is None:
                    return {"ok": False, "error": "播放列表不存在"}
                if all_flag:
                    removed = len(pl.get("items") or [])
                    pl["items"] = []
                else:
                    kept, removed = _playlist_match_keys(pl, keys)
                    pl["items"] = kept
                if removed:
                    pl["updated_at"] = int(time.time())
                    _pl_save(store)
                total, pname = len(pl.get("items") or []), pl.get("name")
            summary = (f"已清空《{pname}》{removed} 首" if all_flag
                       else f"已从《{pname}》移除 {removed} 首")
            return {"ok": True, "summary": summary[:60], "count": removed,
                    "content": json.dumps({"ok": True, "removed": removed, "count": total},
                                          ensure_ascii=False)}
        if name == "rename_playlist":
            pid = str(args.get("id") or "").strip()
            try:
                nm2 = playlist_store.validate_name(args.get("name"))
            except playlist_store.PlaylistError as e:
                return {"ok": False, "error": e.message}
            with PLAYLISTS_LOCK:
                store = _pl_load()
                pl = playlist_store.find_playlist(store, pid)
                if pl is None:
                    return {"ok": False, "error": "播放列表不存在"}
                pl["name"] = nm2
                pl["updated_at"] = int(time.time())
                _pl_save(store)
                total = len(pl.get("items") or [])
            return {"ok": True, "summary": f"已重命名为《{nm2}》"[:60], "count": total,
                    "content": json.dumps({"ok": True, "id": pid, "name": nm2}, ensure_ascii=False)}
        if name == "delete_playlist":
            pid = str(args.get("id") or "").strip()
            with PLAYLISTS_LOCK:
                store = _pl_load()
                pl = playlist_store.find_playlist(store, pid)
                if pl is None:
                    return {"ok": False, "error": "播放列表不存在"}
                nm, total = pl.get("name"), len(pl.get("items") or [])
                store["playlists"] = [p for p in (store.get("playlists") or [])
                                      if p.get("id") != pid]
                _pl_save(store)
            return {"ok": True,
                    "summary": f"已删除播放列表《{nm}》（不会删除本地音频文件）"[:60],
                    "count": total,
                    "content": json.dumps({"ok": True, "deleted": nm, "count": total},
                                          ensure_ascii=False)}
        if name == "download_playlist":
            pid = str(args.get("id") or "").strip()
            try:
                res = _api_playlist_download({"id": pid})
            except playlist_store.PlaylistError as e:
                if e.code == "BUSY":
                    return {"ok": False, "error": "已有下载任务在跑，请等待完成或取消后再试"}
                return {"ok": False, "error": e.message}
            job = res.get("job") or {}
            summary = f"已创建播放列表下载任务：{job.get('title', '')}（{res.get('queued', 0)} 首）"
            return {"ok": True, "summary": summary[:60], "count": int(res.get("queued") or 0),
                    "content": json.dumps({"ok": True, "job": job, "queued": res.get("queued"),
                                           "skipped": res.get("skipped")}, ensure_ascii=False)}
        return {"ok": False, "error": f"未知工具：{name}"}
    except KuwoError as e:
        return {"ok": False, "error": _sanitize_error_text(str(e))[:120] or "工具执行失败"}
    except Exception as e:  # noqa: BLE001
        logging.warning("assistant tool %s failed: %s", name, _sanitize_error_text(str(e))[:200])
        return {"ok": False, "error": _sanitize_error_text(str(e))[:120] or "工具执行失败"}


def _clip_tool_content(text: str) -> str:
    return _clip_text(text, ASSISTANT_TOOL_CONTENT_MAX)


# -- confirm gate (1.0.0-beta.2 SSE event #7) -------------------------------

ASSISTANT_CONFIRM_TIMEOUT = 60
ASSISTANT_CONFIRM_TTL_MS = 60000
ASSISTANT_CONFIRMS: dict[str, dict] = {}
ASSISTANT_CONFIRMS_LOCK = threading.Lock()
ASSISTANT_CONFIRM_TOOLS = ("remove_from_playlist", "delete_playlist", "download_playlist")


def _assistant_confirm_plan(name: str, args: dict) -> dict:
    """计算 confirm 事件的 action / summary / count / items（不含 key / 绝对路径）。"""
    pid = str(args.get("id") or "").strip()
    action = name
    count = 0
    names5: list[str] = []
    try:
        with PLAYLISTS_LOCK:
            store = _pl_load()
            pl = playlist_store.find_playlist(store, pid)
    except Exception:  # noqa: BLE001
        pl = None
    pname = str((pl or {}).get("name") or "")
    items = list((pl or {}).get("items") or [])
    if name == "delete_playlist":
        count = len(items)
        names5 = [str(it.get("name") or "") for it in items[:5] if it.get("name")]
        summary = (f"删除播放列表《{pname}》（{count} 首）？不会删除已下载的音频文件"
                   if pl else "删除播放列表？")
    elif name == "remove_from_playlist":
        if args.get("all") is True:
            action = "clear_playlist"
            count = len(items)
            names5 = [str(it.get("name") or "") for it in items[:5] if it.get("name")]
            summary = f"清空播放列表《{pname}》的全部 {count} 首条目？"
        else:
            keys = args.get("keys") if isinstance(args.get("keys"), list) else []
            want = {str(k).strip() for k in keys if isinstance(k, str) and str(k).strip()}
            matched = [it for it in items
                       if playlist_store.item_key(it) in want
                       or str(it.get("rid") or "").strip() in want]
            count = len(matched)
            names5 = [str(it.get("name") or "") for it in matched[:5] if it.get("name")]
            summary = (f"从播放列表《{pname}》移除 {count} 首条目？" if pl
                       else "从播放列表移除条目？")
    elif name == "download_playlist":
        lib = _playlist_library_paths()
        dl = _playlist_downloading_rids()
        _, sitems = _playlist_state_counts(pl or {}, lib, dl)
        pending = [it for it in sitems if it["state"] == "pending" and it["rid"]]
        count = len(pending)
        names5 = [it["name"] for it in pending[:5] if it.get("name")]
        summary = (f"批量下载播放列表《{pname}》的 {count} 首待下载曲目？" if pl
                   else "批量下载播放列表的待下载曲目？")
    else:
        summary = ""
    return {"action": action, "summary": _clip_text(summary, 120),
            "count": int(count), "items": names5[:5]}


def _assistant_confirm_gate(stream: "_SSEStream", sid: str, tool: str, args: dict) -> str:
    """发 confirm 事件并阻塞等待 POST /api/assistant/confirm。

    返回 approved / rejected / timeout / gone。
    """
    plan = _assistant_confirm_plan(tool, args)
    confirm_id = "cf_" + uuid.uuid4().hex[:8]
    evt = threading.Event()
    rec = {"confirm_id": confirm_id, "sid": sid, "tool": tool, "action": plan["action"],
           "approve": None, "created_at": time.time(), "event": evt}
    with ASSISTANT_CONFIRMS_LOCK:
        ASSISTANT_CONFIRMS[confirm_id] = rec
    ok = stream.send("confirm", confirm_id=confirm_id, tool=tool, action=plan["action"],
                     summary=plan["summary"], count=plan["count"], items=plan["items"],
                     ttl_ms=ASSISTANT_CONFIRM_TTL_MS)
    if not ok:
        with ASSISTANT_CONFIRMS_LOCK:
            ASSISTANT_CONFIRMS.pop(confirm_id, None)
        return "gone"
    deadline = time.time() + float(ASSISTANT_CONFIRM_TIMEOUT)
    while True:
        if evt.wait(0.2):
            break
        if stream.client_gone:
            with ASSISTANT_CONFIRMS_LOCK:
                ASSISTANT_CONFIRMS.pop(confirm_id, None)
            return "gone"
        if time.time() >= deadline:
            break
    with ASSISTANT_CONFIRMS_LOCK:
        cur = ASSISTANT_CONFIRMS.pop(confirm_id, None) or rec
        approve = cur.get("approve")
    if approve is True:
        return "approved"
    if approve is False:
        return "rejected"
    return "timeout"


def _assistant_confirm_answer(data: dict) -> tuple[int, dict]:
    """POST /api/assistant/confirm 的纯处理（返回 (status, payload)）。"""
    if not isinstance(data, dict):
        return 400, {"ok": False, "error": "请求格式错误"}
    if "approve" not in data or not isinstance(data.get("approve"), bool):
        return 400, {"ok": False, "error": "approve 必须是布尔值"}
    cid = data.get("confirm_id")
    sid = data.get("id")
    if not isinstance(cid, str) or not cid:
        return 404, {"ok": False, "error": "确认已失效或不存在"}
    with ASSISTANT_CONFIRMS_LOCK:
        rec = ASSISTANT_CONFIRMS.get(cid)
        if rec is None or rec.get("approve") is not None or rec.get("sid") != sid:
            return 404, {"ok": False, "error": "确认已失效或不存在"}
        rec["approve"] = bool(data.get("approve"))
        rec["event"].set()
    return 200, {"ok": True, "accepted": True}


def _cancel_pending_confirms(sid: str) -> int:
    """把某会话挂起的确认按「拒绝」唤醒（/api/assistant/reset 用）。"""
    n = 0
    with ASSISTANT_CONFIRMS_LOCK:
        for rec in ASSISTANT_CONFIRMS.values():
            if rec.get("sid") == sid and rec.get("approve") is None:
                rec["approve"] = False
                rec["event"].set()
                n += 1
    return n


# -- SSE writer ------------------------------------------------------------

class _SSEStream:
    def __init__(self, handler: "Handler") -> None:
        self.handler = handler
        self.seq = 0
        self.closed = False
        self.client_gone = False

    def start(self) -> None:
        h = self.handler
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream; charset=utf-8")
        h.send_header("Cache-Control", "no-cache")
        h.send_header("X-Accel-Buffering", "no")
        h.send_header("Connection", "close")
        h.end_headers()
        h.close_connection = True

    def send(self, typ: str, **fields) -> bool:
        if self.closed or self.client_gone:
            return False
        self.seq += 1
        payload = {"type": typ, "seq": self.seq}
        payload.update(fields)
        frame = ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode("utf-8")
        try:
            self.handler.wfile.write(frame)
            self.handler.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            self.client_gone = True
            return False

    def finish(self) -> None:
        self.closed = True


def _stream_assistant_chat(stream: _SSEStream, sid: str, message: str) -> None:
    """跑一次对话回合（工具循环）；所有异常都映射成 error 事件，不发 500。"""
    global _ASSISTANT_KEY
    cfg = _assistant_cfg()
    key = str(cfg.get("api_key") or "").strip()
    prev_key = _ASSISTANT_KEY
    _ASSISTANT_KEY = key
    try:
        _run_assistant_turn(stream, sid, message, cfg, key)
    except AssistantUpstreamError as e:
        stream.send("error", code=e.code, message=_clip_text(_sanitize_error_text(e.message, key), 120))
    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
        pass
    except Exception as e:  # noqa: BLE001
        logging.warning("assistant chat failed: %s", _sanitize_error_text(str(e), key)[:200])
        if not stream.client_gone:
            stream.send("error", code="INTERNAL", message="助手内部错误，请稍后重试")
    finally:
        stream.finish()
        _ASSISTANT_KEY = prev_key
        ASSISTANT_SESSIONS.release(sid)


def _run_assistant_turn(stream: _SSEStream, sid: str, message: str, cfg: dict, key: str) -> None:
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    model = str(cfg.get("model") or "")
    timeout_s = max(1, int(cfg.get("timeout_s") or 90))
    max_rounds = max(1, int(cfg.get("max_tool_rounds") or 6))
    url = _assistant_endpoint(base_url, "/chat/completions")

    history = ASSISTANT_SESSIONS.get_messages(sid)
    history.append({"role": "user", "content": message})
    history = ASSISTANT_SESSIONS._trim(history)

    for round_no in range(max_rounds + 1):
        messages = [{"role": "system", "content": ASSISTANT_SYSTEM_PROMPT}] + history
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "tools": ASSISTANT_TOOL_SPECS,
            "tool_choice": "auto",
        }
        try:
            resp = _assistant_open_upstream(url, key, body, timeout_s)
        except Exception as e:  # noqa: BLE001
            raise _map_upstream_exception(e, key) from None

        stripper = MoodStripper()
        accum: dict[int, dict] = {}
        content_parts: list[str] = []
        finish_reason = ""
        try:
            status = getattr(resp, "status", None)
            if status is None and hasattr(resp, "getcode"):
                try:
                    status = resp.getcode()
                except Exception:  # noqa: BLE001
                    status = 200
            ctype = ""
            try:
                ctype = str(resp.headers.get("Content-Type") or "").lower()
            except Exception:  # noqa: BLE001
                ctype = ""
            if ctype and "text/event-stream" not in ctype and "json" in ctype:
                raw = resp.read()
                try:
                    payload = json.loads(raw.decode("utf-8", "replace"))
                except Exception:  # noqa: BLE001
                    payload = {}
                content, calls, finish = _parse_json_completion(payload if isinstance(payload, dict) else {})
                for ev_t, val in stripper.feed(content):
                    _emit_mood(stream, ev_t, val)
                    if ev_t == "text":
                        content_parts.append(val)
                        if not stream.send("delta", text=val):
                            return
                for ev_t, val in stripper.flush():
                    _emit_mood(stream, ev_t, val)
                    if ev_t == "text":
                        content_parts.append(val)
                        if not stream.send("delta", text=val):
                            return
                for c in calls:
                    accum[int(c.get("index", 0))] = dict(c)
                finish_reason = finish
            else:
                while True:
                    try:
                        raw_line = resp.readline()
                    except Exception as e:  # noqa: BLE001
                        raise _map_upstream_exception(e, key) from None
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", "replace").strip("\r\n")
                    if not line or line.startswith(":") or not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except Exception:  # noqa: BLE001
                        continue
                    if isinstance(obj, dict) and obj.get("error"):
                        err = obj["error"]
                        msg = err.get("message") if isinstance(err, dict) else str(err)
                        raise AssistantUpstreamError("UPSTREAM", _sanitize_error_text(msg or "上游返回错误", key))
                    choices = obj.get("choices") if isinstance(obj, dict) else None
                    if not isinstance(choices, list) or not choices:
                        continue
                    c0 = choices[0] if isinstance(choices[0], dict) else {}
                    delta = c0.get("delta") if isinstance(c0.get("delta"), dict) else {}
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        for ev_t, val in stripper.feed(piece):
                            _emit_mood(stream, ev_t, val)
                            if ev_t == "text":
                                content_parts.append(val)
                                if not stream.send("delta", text=val):
                                    return
                    tcs = delta.get("tool_calls")
                    if isinstance(tcs, list):
                        for tc in tcs:
                            if not isinstance(tc, dict):
                                continue
                            idx = int(tc.get("index") or 0)
                            slot = accum.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = str(tc.get("id"))
                            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                            nm = fn.get("name")
                            if isinstance(nm, str) and nm:
                                if not slot["name"]:
                                    slot["name"] = nm
                                else:
                                    slot["name"] += nm
                            args_piece = fn.get("arguments")
                            if isinstance(args_piece, str):
                                slot["arguments"] += args_piece
                            elif isinstance(args_piece, dict):
                                slot["arguments"] += json.dumps(args_piece, ensure_ascii=False)
                    fr = c0.get("finish_reason")
                    if isinstance(fr, str) and fr:
                        finish_reason = fr
                for ev_t, val in stripper.flush():
                    _emit_mood(stream, ev_t, val)
                    if ev_t == "text":
                        content_parts.append(val)
                        if not stream.send("delta", text=val):
                            return
        finally:
            try:
                resp.close()
            except Exception:  # noqa: BLE001
                pass

        content_text = "".join(content_parts)
        tool_calls = [accum[k] for k in sorted(accum.keys()) if accum[k].get("name")]
        if tool_calls:
            if round_no >= max_rounds:
                stream.send("error", code="TOO_MANY_ROUNDS", message="工具调用轮数过多，已停止")
                return
            history.append({
                "role": "assistant",
                "content": content_text or None,
                "tool_calls": [{
                    "id": c["id"] or f"call_{i}",
                    "type": "function",
                    "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
                } for i, c in enumerate(tool_calls)],
            })
            for i, c in enumerate(tool_calls):
                if stream.client_gone:
                    return
                call_id = c["id"] or f"call_{i}"
                args = _parse_tool_args(c["arguments"])
                safe_args = _sanitize_args(args)
                if c["name"] in ASSISTANT_CONFIRM_TOOLS:
                    outcome = _assistant_confirm_gate(stream, sid, c["name"], args)
                    if outcome == "gone":
                        return
                    if outcome != "approved":
                        if outcome == "rejected":
                            ev_error = "用户已取消"
                            hist = {"ok": False, "cancelled": True, "error": "用户已取消，操作未执行"}
                        else:
                            ev_error = "确认超时，已取消"
                            hist = {"ok": False, "cancelled": True, "timed_out": True,
                                    "error": "确认超时，已取消"}
                        ev = {"id": call_id, "name": c["name"], "ok": False,
                              "cancelled": True, "error": ev_error}
                        if not stream.send("tool_result", **ev):
                            return
                        history.append({"role": "tool", "tool_call_id": call_id,
                                        "content": json.dumps(hist, ensure_ascii=False)})
                        continue
                if not stream.send("tool_call", id=call_id, name=c["name"], args=safe_args):
                    return
                result = _execute_tool(c["name"], args)
                ok = bool(result.get("ok"))
                ev = {"id": call_id, "name": c["name"], "ok": ok}
                if result.get("summary") is not None:
                    ev["summary"] = _clip_text(str(result["summary"]), 60)
                if not ok:
                    ev["error"] = _clip_text(_sanitize_error_text(str(result.get("error") or "工具执行失败"), key), 120)
                if isinstance(result.get("count"), int):
                    ev["count"] = result["count"]
                if not stream.send("tool_result", **ev):
                    return
                tool_content = _clip_tool_content(str(result.get("content") or json.dumps(
                    {"ok": ok, "error": result.get("error", "")}, ensure_ascii=False)))
                history.append({"role": "tool", "tool_call_id": call_id, "content": tool_content})
            history = ASSISTANT_SESSIONS._trim(history)
            ASSISTANT_SESSIONS.set_messages(sid, history)
            continue
        # plain answer
        if finish_reason == "error":
            raise AssistantUpstreamError("UPSTREAM", "上游推理出错")
        history.append({"role": "assistant", "content": content_text})
        ASSISTANT_SESSIONS.set_messages(sid, history)
        stream.send("done", finish="ok")
        return
    stream.send("error", code="TOO_MANY_ROUNDS", message="工具调用轮数过多，已停止")


def _emit_mood(stream: _SSEStream, ev_t: str, val: object) -> None:
    if ev_t == "close":
        cue = str(val or "").strip().lower()
        if cue in ASSISTANT_CUES:
            stream.send("emotion", cue=cue, intensity=0.7)


def _assistant_list_models() -> dict:
    global _ASSISTANT_KEY
    cfg = _assistant_cfg()
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    key = str(cfg.get("api_key") or "").strip()
    if not base_url or not key:
        raise AssistantUpstreamError("NOT_CONFIGURED", "请先在设置中填写 API 地址与 API Key")
    url = _assistant_endpoint(base_url, "/v1/models") if not re.search(r"/v\d+$", base_url) else base_url + "/models"
    prev = _ASSISTANT_KEY
    _ASSISTANT_KEY = key
    try:
        try:
            resp = _assistant_open_models(url, key)
        except Exception as e:  # noqa: BLE001
            raise _map_upstream_exception(e, key) from None
        try:
            raw = resp.read()
        except Exception as e:  # noqa: BLE001
            raise _map_upstream_exception(e, key) from None
        finally:
            try:
                resp.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            raise AssistantUpstreamError("UPSTREAM", "上游模型列表格式无法解析") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise AssistantUpstreamError("UPSTREAM", "上游模型列表格式无法解析")
        models = []
        for item in payload["data"]:
            if not isinstance(item, dict) or not str(item.get("id") or "").strip():
                continue
            entry = {"id": str(item.get("id"))[:200]}
            if isinstance(item.get("owned_by"), str):
                entry["owned_by"] = item["owned_by"][:120]
            tc = item.get("tool_call")
            if isinstance(tc, bool):
                entry["tool_call"] = tc
            models.append(entry)
        return {"ok": True, "models": models[:200]}
    finally:
        _ASSISTANT_KEY = prev


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "InfinityMusicDownloader/" + APP_VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        logging.debug("%s " + fmt, self.address_string(), *args)

    # -- helpers ----------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _err(self, msg: str, code: int = 400) -> None:
        self._json({"ok": False, "error": msg}, code)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("request body too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def _q(self, qs: dict, key: str, default: str = "") -> str:
        vals = qs.get(key)
        return vals[0] if vals else default

    # -- local player ------------------------------------------------
    def _send_audio(self, qs: dict, head_only: bool = False) -> None:
        try:
            file_path, ext = _resolve_audio_path(self._q(qs, "path"))
        except PlayerPathError as e:
            self._err(e.message, e.status)
            return
        if not os.path.isfile(file_path):
            self._err("音频文件不存在", 404)
            return
        try:
            size = os.path.getsize(file_path)
        except OSError:
            self._err("音频文件不存在", 404)
            return
        if size <= 0:
            self._err("音频文件为空", 404)
            return
        range_header = self.headers.get("Range") or ""
        try:
            byte_range = _parse_byte_range(range_header, size)
        except ValueError:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if byte_range is None:
            start, end, code = 0, size - 1, 200
        else:
            start, end = byte_range
            code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", AUDIO_MIME[ext])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head_only:
            return
        try:
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 浏览器切歌/拖动进度时会主动中止旧请求，安静结束即可。
            pass
        except OSError:
            logging.exception("audio stream failed: %s", self.path)

    def _send_cover(self, qs: dict, head_only: bool = False) -> None:
        """GET /api/cover：本地曲库 / 播放列表的专辑封面（sidecar → 内嵌 → kuwo 远程兜底 + 缓存）。"""
        rel = (self._q(qs, "path") or "").strip()
        rid = (self._q(qs, "rid") or "").strip()
        name = self._q(qs, "name").strip()
        artist = self._q(qs, "artist").strip()
        album = self._q(qs, "album").strip()
        if not rel and not rid and not name:
            self._err("缺少封面参数（path / rid / name）")
            return
        file_path = ""
        rel_norm = ""
        if rel:
            try:
                candidate, _ext = _resolve_audio_path(rel)
            except PlayerPathError as e:
                self._err(e.message, e.status)
                return
            try:
                rel_norm = os.path.relpath(candidate, _out_dir_abs()).replace("\\", "/")
            except ValueError:
                rel_norm = ""
            if os.path.isfile(candidate) and os.path.getsize(candidate) > 0:
                file_path = candidate
                if not name:
                    t, a = _parse_track_meta(os.path.basename(candidate))
                    name, artist = t, (artist or a)
                if not album:
                    album = os.path.basename(os.path.dirname(candidate))
        if rid and not name:
            nm, ar, al = _cover_meta_for_rid(rid)
            name = name or nm
            artist = artist or ar
            album = album or al
        if file_path and not rid:
            rid = _playlist_rid_for_path(rel_norm) or ""
            if rid and not name:
                nm, ar, al = _cover_meta_for_rid(rid)
                name, artist, album = (nm or name), (ar or artist), (al or album)
        try:
            got = covers.get_cover(path=file_path or None, rid=rid, name=name, artist=artist, album=album)
        except Exception:  # noqa: BLE001
            logging.exception("cover lookup failed")
            got = None
        if not got:
            self._err("暂无封面", 404)
            return
        data, mime = got
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if head_only:
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _send_lyric(self, qs: dict) -> None:
        try:
            lrc_path = _resolve_lyric_path(self._q(qs, "path"))
        except PlayerPathError as e:
            self._err(e.message, e.status)
            return
        body = b""
        if os.path.isfile(lrc_path):
            try:
                if os.path.getsize(lrc_path) > PLAYER_MAX_LYRIC_BYTES:
                    self._err("歌词文件过大", 400)
                    return
                with open(lrc_path, "rb") as f:
                    text = f.read().decode("utf-8-sig", "replace")
                body = text.encode("utf-8")
            except OSError:
                self._err("读取歌词失败", 404)
                return
        # 无同名 .lrc 时返回 200 空串（不是 404）。
        self._send(200, body, "text/plain; charset=utf-8")

    def _send_online_lyric(self, qs: dict) -> None:
        rid = self._q(qs, "rid").strip()
        if not rid:
            self._err("缺少 rid", 400)
            return
        try:
            _raw, lrc = kuwo.get_lyric(rid)
        except Exception as e:  # noqa: BLE001
            logging.warning("online lyric failed rid=%s: %s", rid, e)
            self._err(_stream_error_message(e)[:200], 502)
            return
        body = str(lrc or "").encode("utf-8")
        self._send(200, body, "text/plain; charset=utf-8")

    def _send_416(self, total: int | None = None) -> None:
        self.send_response(416)
        if total is not None:
            self.send_header("Content-Range", f"bytes */{total}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _relay_upstream(self, up, skip: int = 0, limit: int | None = None) -> None:
        """把上游响应体按块转发给客户端；可跳过开头或只转发指定长度。"""
        skip_left = max(0, int(skip or 0))
        remaining = None if limit is None else max(0, int(limit))
        while remaining is None or remaining > 0:
            want = STREAM_CHUNK_SIZE
            if skip_left > 0:
                # 跳过阶段始终按大块读取；不能被剩余输出长度压成小分块。
                want = min(want, skip_left)
            elif remaining is not None:
                want = min(want, remaining)
            chunk = up.read(want)
            if not chunk:
                break
            if skip_left > 0:
                if len(chunk) <= skip_left:
                    skip_left -= len(chunk)
                    continue
                chunk = chunk[skip_left:]
                skip_left = 0
            if remaining is not None:
                if remaining <= 0:
                    break
                if len(chunk) > remaining:
                    chunk = chunk[:remaining]
            self.wfile.write(chunk)
            if remaining is not None:
                remaining -= len(chunk)

    def _send_stream(self, qs: dict, head_only: bool = False) -> None:
        """在线试听代理：后端解析并转发上游音频流；不落盘、不建 Job、不暴露直链。"""
        rid = self._q(qs, "rid").strip()
        if not rid:
            self._err("缺少 rid", 400)
            return
        quality = (self._q(qs, "quality", "mp3_128") or "mp3_128").strip().lower()
        if quality not in STREAM_QUALITIES:
            self._err("quality 仅支持 mp3_128、mp3_320 或 flac", 400)
            return
        try:
            info, ctype = _resolve_stream_target(rid, quality)
        except Exception as e:  # noqa: BLE001
            logging.warning("stream resolve failed rid=%s quality=%s: %s", rid, quality, e)
            self._err(_stream_error_message(e), 502)
            return
        client_range = (self.headers.get("Range") or "").strip()
        if client_range and not head_only and not _valid_client_range_syntax(client_range):
            total = _probe_stream_total(info["url"])
            self._send_416(total)
            return
        upstream_range = "bytes=0-0" if head_only else client_range
        try:
            up = _open_stream_upstream(info["url"], upstream_range)
        except urllib.error.HTTPError as e:
            try:
                if e.code == 416:
                    total = _content_range_total(e.headers.get("Content-Range", "") if e.headers else "")
                    if total is None:
                        total = _probe_stream_total(info["url"])
                    self._send_416(total)
                else:
                    self._err(_stream_error_message(e), 502)
            finally:
                try:
                    e.close()
                except Exception:  # noqa: BLE001
                    pass
            return
        except Exception as e:  # noqa: BLE001
            logging.warning("stream upstream open failed rid=%s: %s", rid, e)
            self._err(_stream_error_message(e), 502)
            return

        sent_headers = False
        try:
            status = getattr(up, "status", None)
            if status is None and hasattr(up, "getcode"):
                status = up.getcode()
            status = int(status or 200)
            hdrs = up.headers

            def h(name: str) -> str:
                try:
                    return str(hdrs.get(name) or "")
                except Exception:  # noqa: BLE001
                    return ""

            if head_only:
                total = _content_range_total(h("Content-Range"))
                if total is None:
                    cl = h("Content-Length")
                    if cl.isdigit():
                        total = int(cl)
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                if total is not None:
                    self.send_header("Content-Length", str(total))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                sent_headers = True
                return

            if status == 416:
                total = _content_range_total(h("Content-Range"))
                if total is None:
                    total = _probe_stream_total(info["url"])
                self._send_416(total)
                return
            if status not in (200, 206):
                self._err(f"在线试听上游返回异常状态 {status}", 502)
                return

            if not client_range:
                cl = h("Content-Length")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                if cl.isdigit():
                    self.send_header("Content-Length", cl)
                else:
                    # 没有长度时用连接关闭界定响应体。
                    self.close_connection = True
                    self.send_header("Connection", "close")
                if status == 206:
                    cr = h("Content-Range")
                    if cr:
                        self.send_header("Content-Range", cr)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                sent_headers = True
                self._relay_upstream(up)
                return

            if status == 206:
                cr = h("Content-Range")
                if not cr:
                    self._err("在线试听上游未返回分段信息", 502)
                    return
                cl = h("Content-Length")
                m = re.search(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr)
                expected = None
                if m:
                    expected = int(m.group(2)) - int(m.group(1)) + 1
                elif cl.isdigit():
                    expected = int(cl)
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", cr)
                if cl.isdigit():
                    self.send_header("Content-Length", cl)
                elif expected is not None:
                    self.send_header("Content-Length", str(expected))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                sent_headers = True
                self._relay_upstream(up, limit=expected)
                return

            # 上游忽略 Range 返回 200：用 Content-Length 自行跳过/截断。
            cl = h("Content-Length")
            if not cl.isdigit():
                self._err("在线试听上游不支持分段播放", 502)
                return
            total = int(cl)
            try:
                rng = _parse_byte_range(client_range, total)
            except ValueError:
                self._send_416(total)
                return
            if rng is None:
                self._err("在线试听请求范围无效", 400)
                return
            start, end = rng
            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            sent_headers = True
            self._relay_upstream(up, skip=start, limit=length)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 客户端切歌/拖动进度会主动中止旧请求，安静结束。
            pass
        except Exception:  # noqa: BLE001
            if sent_headers:
                logging.exception("stream relay failed rid=%s", rid)
            else:
                logging.exception("stream setup failed rid=%s", rid)
                try:
                    self._err("在线试听服务暂时不可用", 502)
                except Exception:  # noqa: BLE001
                    pass
        finally:
            try:
                up.close()
            except Exception:  # noqa: BLE001
                pass

    def _send_vendor(self, rel: str) -> None:
        try:
            file_path, ctype = _resolve_vendor_file(rel)
        except PlayerPathError as e:
            self._err(e.message, e.status)
            return
        if not os.path.isfile(file_path):
            self._err("静态资源不存在", 404)
            return
        try:
            with open(file_path, "rb") as f:
                body = f.read()
        except OSError:
            self._err("静态资源不存在", 404)
            return
        self._send(200, body, ctype)

    def _send_ui_v2(self, rel: str) -> None:
        """服务 /ui-v2/<rel>：UI v2 设计资产（tokens / glass / 图标 / 壁纸 / 徽章）。"""
        try:
            file_path, ctype = _resolve_ui_v2_file(rel)
        except PlayerPathError as e:
            self._err(e.message, e.status)
            return
        if not os.path.isfile(file_path):
            self._err("静态资源不存在", 404)
            return
        try:
            with open(file_path, "rb") as f:
                body = f.read()
        except OSError:
            self._err("静态资源不存在", 404)
            return
        self._send(200, body, ctype)

    def _send_mascot(self, rel: str) -> None:
        """服务 /mascot/<file>（自研零依赖脚本，仅 .js/.md/.txt）。"""
        from urllib.parse import unquote as _unq
        raw = _unq(rel or "")
        try:
            if not raw or "\x00" in raw:
                raise PlayerPathError("缺少静态资源路径")
            norm = raw.replace("\\", "/")
            parts = [p for p in norm.split("/") if p not in ("", ".")]
            if not parts or any(p == ".." or ":" in p or "/" in p for p in parts):
                raise PlayerPathError("非法静态资源路径")
            root = os.path.abspath(str(MASCOT_DIR))
            cand = os.path.abspath(os.path.join(root, *parts))
            if os.path.commonpath([os.path.normcase(root), os.path.normcase(cand)]) != os.path.normcase(root):
                raise PlayerPathError("非法静态资源路径")
            ext = os.path.splitext(cand)[1].lower()
            if ext not in (".js", ".md", ".txt"):
                raise PlayerPathError("不支持的静态资源类型")
            if not os.path.isfile(cand):
                raise PlayerPathError("静态资源不存在", 404)
            with open(cand, "rb") as f:
                body = f.read()
        except PlayerPathError as e:
            self._err(e.message, e.status)
            return
        except OSError:
            self._err("静态资源不存在", 404)
            return
        ctype = "application/javascript; charset=utf-8" if ext == ".js" else "text/plain; charset=utf-8"
        self._send(200, body, ctype)

    def do_HEAD(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/audio":
            self._send_audio(parse_qs(parsed.query), head_only=True)
            return
        if parsed.path == "/api/cover":
            self._send_cover(parse_qs(parsed.query, keep_blank_values=True), head_only=True)
            return
        if parsed.path == "/api/stream":
            self._send_stream(parse_qs(parsed.query, keep_blank_values=True), head_only=True)
            return
        if parsed.path.startswith("/vendor/"):
            self._send_vendor(parsed.path[len("/vendor/"):])
            return
        if parsed.path.startswith("/mascot/"):
            self._send_mascot(parsed.path[len("/mascot/"):])
            return
        if parsed.path.startswith("/ui-v2/"):
            self._send_ui_v2(parsed.path[len("/ui-v2/"):])
            return
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- GET --------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query, keep_blank_values=True)
        try:
            if path in ("/", "/index.html"):
                try:
                    html = (WEB_DIR / "index.html").read_bytes()
                except OSError:
                    self._send(500, b"web/index.html missing", "text/plain; charset=utf-8")
                    return
                self._send(200, html, "text/html; charset=utf-8")
                return
            if path == "/favicon.ico":
                # 浏览器/任务栏默认会请求 /favicon.ico：返回企划应用图标（icon_app_A 多尺寸 ico），而非 204 空白
                ico = UI_V2_DIR / "assets" / "app" / "icon_app_A.ico"
                try:
                    if ico.is_file():
                        self._send(200, ico.read_bytes(), "image/x-icon")
                        return
                except OSError:
                    pass
                self._send(204, b"", "image/x-icon")
                return
            if path.startswith("/vendor/"):
                self._send_vendor(path[len("/vendor/"):])
                return
            if path.startswith("/mascot/"):
                self._send_mascot(path[len("/mascot/"):])
                return
            if path.startswith("/ui-v2/"):
                self._send_ui_v2(path[len("/ui-v2/"):])
                return
            if path == "/api/assistant/config":
                self._json(_assistant_config_public())
                return
            if path == "/api/ping":
                self._json({"ok": True, "app": APP_ID, "version": APP_VERSION})
                return
            if path == "/api/config":
                # 非致命读取：配置损坏时返回默认值 + load_error，界面可提示而不是白屏
                cfg = load_config_or_default()
                payload = {"ok": True, "config": _public_config(cfg)}
                err = cfg.get("load_error") or ""
                if not err and cfg.get("out_dir") == _default_out_dir() and cfg.get("port") == DEFAULT_PORT:
                    # 配置读取失败时 load_config_or_default 回退默认值；若磁盘上的 config.json 实际存在却读不了，
                    # 补一个 load_error 让界面/调用方能看见“这不是用户保存的默认值”。
                    try:
                        if CONFIG_PATH.exists():
                            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                            if not isinstance(raw, dict):
                                err = "配置文件内容无效（顶层必须是对象）"
                    except PermissionError:
                        err = f"配置文件被占用或无读取权限：{CONFIG_PATH}"
                    except json.JSONDecodeError as e:
                        err = f"配置文件内容已损坏（JSON 解析失败，第 {e.lineno} 行）"
                    except OSError as e:
                        err = f"配置文件无法读取：{e}"
                if err:
                    payload["config_error"] = err
                self._json(payload)
                return
            if path == "/api/agent/guide":
                self._json({"ok": True, "guide": _agent_guide()})
                return
            if path == "/api/library":
                self._json(_library_payload())
                return
            if path == "/api/playlists":
                self._json(_api_playlists_list())
                return
            if path == "/api/playlist":
                self._json(_api_playlist_detail(self._q(qs, "id")))
                return
            if path == "/api/cover":
                self._send_cover(qs)
                return
            if path == "/api/audio":
                self._send_audio(qs)
                return
            if path == "/api/stream":
                self._send_stream(qs)
                return
            if path == "/api/lyric":
                if "rid" in qs:
                    self._send_online_lyric(qs)
                else:
                    self._send_lyric(qs)
                return
            if path == "/api/album/search":
                keyword = (self._q(qs, "q") or self._q(qs, "keyword")).strip()
                if not keyword:
                    self._err("缺少搜索关键词 q")
                    return
                page = max(1, int(self._q(qs, "page", "1") or 1))
                size = min(30, max(1, int(self._q(qs, "size", "12") or 12)))
                albums = [a.brief() for a in kuwo.search_album(keyword, page, size)]
                self._json({"ok": True, "keyword": keyword, "albums": albums,
                            "page": page, "size": size})
                return
            if path == "/api/search/album":
                keyword = (self._q(qs, "keyword") or self._q(qs, "q")).strip()
                if not keyword:
                    self._err("缺少搜索关键词 keyword")
                    return
                page = max(1, int(self._q(qs, "page", "1") or 1))
                size = min(30, max(1, int(self._q(qs, "size", "12") or 12)))
                albums = [a.brief() for a in kuwo.search_album(keyword, page, size)]
                self._json({"ok": True, "keyword": keyword, "albums": albums,
                            "page": page, "size": size})
                return
            if path == "/api/search/song":
                keyword = self._q(qs, "keyword").strip()
                if not keyword:
                    self._err("缺少搜索关键词 keyword")
                    return
                page = max(1, int(self._q(qs, "page", "1") or 1))
                size = min(30, max(1, int(self._q(qs, "size", "12") or 12)))
                songs = [_song_public(s) for s in kuwo.search_music(keyword, page, size)]
                self._json({"ok": True, "keyword": keyword, "songs": songs,
                            "page": page, "size": size})
                return
            if path == "/api/search/lyric":
                q = self._q(qs, "q").strip()
                if not q:
                    self._err("请输入歌词片段或关键词")
                    return
                limit = min(30, max(1, int(self._q(qs, "limit", "10") or 10)))
                songs = [_lyric_public(x) for x in kuwo.search_lyric(q, limit)]
                payload = {"ok": True, "query": q, "limit": limit,
                           "count": len(songs), "songs": songs}
                if not songs:
                    payload["message"] = "没有找到匹配歌词的歌曲，试试更完整的一行歌词，或加上歌名/歌手提示。"
                self._json(payload)
                return
            if path == "/api/album":
                ref = (self._q(qs, "id") or self._q(qs, "url") or self._q(qs, "ref")).strip()
                if not ref:
                    self._err("缺少专辑 id、链接或关键词")
                    return
                matched = "album_ref"
                if not (re.search(r"album_detail/\d+|albumId=\d+", ref) or re.fullmatch(r"\d{2,}", ref)):
                    found = kuwo.search_album(ref, 1, 5)
                    if not found:
                        raise KuwoError(f"没有找到专辑：{ref}")
                    ref = found[0].albumid
                    matched = "keyword_search"
                album, tracks = kuwo.get_album(ref)
                brief = album.brief()
                brief["info"] = album.info
                brief["total"] = len(tracks)
                self._json({"ok": True, "matched_by": matched, "album": brief,
                            "tracks": [t.brief() for t in tracks]})
                return
            if path == "/api/job":
                jid = self._q(qs, "id")
                with JOBS_LOCK:
                    job = JOBS.get(jid)
                if not job:
                    self._json({"ok": False, "error": "任务不存在（服务可能已重启）", "code": "NO_JOB"}, 404)
                    return
                self._json({"ok": True, "job": job.snapshot()})
                return
            if path == "/api/jobs":
                with JOBS_LOCK:
                    jobs = list(JOBS.values())
                jobs.sort(key=lambda j: j.created, reverse=True)
                self._json({"ok": True, "jobs": [j.snapshot() for j in jobs[:12]]})
                return
            self._err("not found", 404)
        except playlist_store.PlaylistError as e:
            payload = {"ok": False, "error": e.message}
            if e.code:
                payload["code"] = e.code
            self._json(payload, e.status)
        except _cfg_store.ConfigError as e:
            self._json({"ok": False, "error": e.message, "code": e.code}, 500)
        except KuwoError as e:
            self._err(str(e)[:300], 502)
        except ValueError as e:
            self._err(str(e)[:200], 400)
        except Exception as e:  # noqa: BLE001
            logging.exception("GET %s failed", self.path)
            self._err(f"内部错误: {e}"[:300], 500)

    # -- POST -------------------------------------------------------------
    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            data = self._body()
            if path == "/api/assistant/chat":
                self._post_assistant_chat(data)
                return
            if path == "/api/assistant/config":
                self._post_assistant_config(data)
                return
            if path == "/api/assistant/reset":
                sid = data.get("id")
                if isinstance(sid, str) and ASSISTANT_ID_RE.match(sid):
                    _cancel_pending_confirms(sid)
                    ASSISTANT_SESSIONS.reset(sid)
                self._json({"ok": True})
                return
            if path == "/api/assistant/models":
                try:
                    self._json(_assistant_list_models())
                except AssistantUpstreamError as e:
                    self._json({"ok": False, "code": e.code, "error": e.message}, 502)
                return
            if path == "/api/assistant/confirm":
                code, payload = _assistant_confirm_answer(data)
                self._json(payload, code)
                return
            if path == "/api/playlists":
                self._json(_api_playlist_create(data))
                return
            if path == "/api/playlist/rename":
                self._json(_api_playlist_rename(data))
                return
            if path == "/api/playlist/delete":
                self._json(_api_playlist_delete(data))
                return
            if path == "/api/playlist/add":
                self._json(_api_playlist_add(data))
                return
            if path == "/api/playlist/remove":
                self._json(_api_playlist_remove(data))
                return
            if path == "/api/playlist/clear":
                self._json(_api_playlist_clear(data))
                return
            if path == "/api/playlist/sort":
                self._json(_api_playlist_sort(data))
                return
            if path == "/api/playlist/reorder":
                self._json(_api_playlist_reorder(data))
                return
            if path == "/api/playlist/download":
                self._json(_api_playlist_download(data))
                return
            if path == "/api/job":
                self._post_job(data)
                return
            if path == "/api/job/cancel":
                jid = str(data.get("id") or "")
                with JOBS_LOCK:
                    job = JOBS.get(jid)
                if not job:
                    self._json({"ok": False, "error": "任务不存在", "code": "NO_JOB"}, 404)
                    return
                job.cancel()
                self._json({"ok": True, "job": job.snapshot()})
                return
            if path == "/api/browse-folder":
                chosen = pick_directory(str(data.get("current") or ""))
                if not chosen:
                    self._json({"ok": True, "cancelled": True, "path": ""})
                    return
                chosen = os.path.abspath(os.path.expanduser(os.path.expandvars(chosen)))
                self._json({"ok": True, "cancelled": False, "path": chosen})
                return
            if path == "/api/config":
                updates: dict = {}
                if "out_dir" in data:
                    out_dir = str(data.get("out_dir") or "").strip().strip('"')
                    if not out_dir:
                        self._err("输出目录不能为空")
                        return
                    out_dir = os.path.abspath(os.path.expanduser(os.path.expandvars(out_dir)))
                    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
                        self._err(f"目录不可写: 目标不是文件夹（{out_dir}）"[:200])
                        return
                    try:
                        os.makedirs(out_dir, exist_ok=True)
                        probe = os.path.join(out_dir, ".write_test")
                        with open(probe, "w", encoding="utf-8") as f:
                            f.write("ok")
                        os.remove(probe)
                    except Exception as e:  # noqa: BLE001
                        self._err(f"目录不可写: {e}"[:200])
                        return
                    updates["out_dir"] = out_dir
                if "default_quality" in data:
                    q = str(data.get("default_quality") or "").strip().lower()
                    if q not in _cfg_store.QUALITIES:
                        self._err("默认质量无效：仅支持 " + " / ".join(_cfg_store.QUALITIES))
                        return
                    updates["default_quality"] = q
                if not updates:
                    self._err("没有可保存的配置项（out_dir / default_quality）")
                    return
                cfg = save_config_updates(updates)
                self._json({"ok": True, "config": _public_config(cfg)})
                return
            if path == "/api/open-folder":
                target = ""
                if data.get("id"):
                    with JOBS_LOCK:
                        job = JOBS.get(str(data["id"]))
                    if job:
                        target = job.out_dir
                elif data.get("target") == "out":
                    target = load_config()["out_dir"]
                elif data.get("path"):
                    # only allow opening paths under the configured out_dir
                    cand = os.path.abspath(str(data["path"]))
                    root = os.path.abspath(load_config()["out_dir"])
                    if cand == root or cand.startswith(root + os.sep):
                        target = cand
                if not target:
                    self._err("目录不存在")
                    return
                os.makedirs(target, exist_ok=True)
                if hasattr(os, "startfile"):
                    os.startfile(target)  # noqa: S606
                self._json({"ok": True, "path": target})
                return
            if path == "/api/shutdown":
                job = _running_job()
                if job:
                    job.cancel()
                self._json({"ok": True})
                # 优雅关闭：不再是 0.4s 后 os._exit(0) 硬杀（会丢落盘/来不及清理）；
                # 由 _shutdown_hook 通知主循环退出，再进行一次配置落盘确认后正常返回。
                threading.Timer(0.25, _graceful_shutdown).start()
                return
            self._err("not found", 404)
        except playlist_store.PlaylistError as e:
            payload = {"ok": False, "error": e.message}
            if e.code:
                payload["code"] = e.code
            self._json(payload, e.status)
        except _cfg_store.ConfigError as e:
            self._json({"ok": False, "error": e.message, "code": e.code}, 500)
        except KuwoError as e:
            self._err(str(e)[:300], 502)
        except (ValueError, json.JSONDecodeError) as e:
            self._err(f"请求格式错误: {e}"[:200], 400)
        except Exception as e:  # noqa: BLE001
            logging.exception("POST %s failed", self.path)
            self._err(f"内部错误: {e}"[:300], 500)

    def _post_assistant_config(self, data: dict) -> None:
        updates: dict = {}
        if "base_url" in data:
            norm, err = _assistant_base_url(data.get("base_url"))
            if err:
                self._err(err, 400)
                return
            updates["base_url"] = norm
        if "model" in data:
            if not isinstance(data.get("model"), str):
                self._err("模型名必须是字符串", 400)
                return
            m = data.get("model").strip()
            if len(m) > 200:
                self._err("模型名过长", 400)
                return
            updates["model"] = m
        if data.get("clear_key") is True:
            updates["api_key"] = ""
        elif "api_key" in data:
            raw_key = data.get("api_key")
            if raw_key is None:
                raw_key = ""
            if not isinstance(raw_key, str):
                self._err("API Key 必须是字符串", 400)
                return
            if raw_key.strip():
                k = raw_key.strip()
                if len(k) > 4000:
                    self._err("API Key 过长", 400)
                    return
                updates["api_key"] = k
            # 省略或空串 → 保留原 key
        for field, lo, hi in (("timeout_s", 1, 600), ("max_tool_rounds", 1, 20)):
            if field in data:
                val = data.get(field)
                if not isinstance(val, int) or isinstance(val, bool) or not (lo <= val <= hi):
                    self._err(f"{field} 必须是 {lo}-{hi} 的整数", 400)
                    return
                updates[field] = val
        try:
            saved = save_assistant_config(updates)
        except OSError:
            self._err("保存配置失败", 500)
            return
        self._json(_assistant_config_public(saved))

    def _post_assistant_chat(self, data: dict) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > ASSISTANT_MAX_BODY:
            self._err("请求体过大", 400)
            return
        if not isinstance(data, dict):
            self._err("请求格式错误", 400)
            return
        sid = data.get("id")
        if not isinstance(sid, str) or not ASSISTANT_ID_RE.match(sid):
            self._err("会话 id 非法（仅允许 1-64 位字母、数字、下划线、短横线）", 400)
            return
        msg = data.get("message")
        if not isinstance(msg, str) or not msg.strip():
            self._err("消息不能为空", 400)
            return
        msg = msg.strip()
        if len(msg) > ASSISTANT_MAX_MESSAGE:
            self._err(f"消息过长（最多 {ASSISTANT_MAX_MESSAGE} 字）", 400)
            return
        cfg = _assistant_cfg()
        if not (str(cfg.get("base_url") or "") and str(cfg.get("model") or "") and str(cfg.get("api_key") or "").strip()):
            self._json({"ok": False, "code": "NOT_CONFIGURED",
                        "error": "请先在设置中填写 API 地址、API Key 与模型"}, 400)
            return
        if not ASSISTANT_SESSIONS.claim(sid):
            self._json({"ok": False, "code": "BUSY", "error": "上一条还在回复中"}, 409)
            return
        stream = _SSEStream(self)
        try:
            stream.start()
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            ASSISTANT_SESSIONS.release(sid)
            return
        _stream_assistant_chat(stream, sid, msg)

    def _post_job(self, data: dict) -> None:
        kind = str(data.get("kind") or "album").strip().lower()
        if kind not in ("album", "song", "songs"):
            self._err("kind 仅支持 song、songs 或 album")
            return

        def _clean_track(t: object) -> dict | None:
            if not isinstance(t, dict) or not str(t.get("rid") or "").strip():
                return None
            try:
                no = int(t.get("no") or 0)
            except (TypeError, ValueError):
                no = 0
            try:
                dur = int(float(t.get("duration") or 0))
            except (TypeError, ValueError):
                dur = 0
            return {
                "rid": str(t.get("rid")).strip(),
                "name": str(t.get("name") or t.get("title") or ""),
                "artist": str(t.get("artist") or ""),
                "duration": max(0, dur),
                "has_lossless": t.get("has_lossless") if isinstance(t.get("has_lossless"), bool) else None,
                "no": no or None,
            }

        if kind == "album":
            album = data.get("album")
            tracks = data.get("tracks")
            if not isinstance(album, dict) or not isinstance(tracks, list) or not tracks:
                self._err("缺少 album 或 tracks")
                return
            if len(tracks) > 500:
                self._err("单次任务曲目过多（最多 500 首）")
                return
            clean_tracks = []
            for t in tracks:
                ct = _clean_track(t)
                if ct is None:
                    self._err("tracks 中存在缺少 rid 的条目")
                    return
                clean_tracks.append(ct)
            album = {
                "albumid": str(album.get("albumid") or ""),
                "name": str(album.get("name") or "未知专辑"),
                "artist": str(album.get("artist") or ""),
                "cover": str(album.get("cover") or ""),
            }
        elif kind == "song":
            raw_song = data.get("song")
            if not isinstance(raw_song, dict):
                self._err("kind=song 时缺少 song 对象")
                return
            ct = _clean_track(raw_song)
            if ct is None:
                self._err("song 缺少 rid")
                return
            clean_tracks = [ct]
            name = ct["name"] or ct["rid"]
            album = {"albumid": "", "name": name, "artist": ct["artist"],
                     "cover": str(raw_song.get("cover") or "")}
        else:  # songs：多曲批量
            tracks = data.get("tracks")
            if not isinstance(tracks, list) or not tracks:
                self._err("kind=songs 时缺少 tracks")
                return
            if len(tracks) > 500:
                self._err("单次任务曲目过多（最多 500 首）")
                return
            clean_tracks = []
            for t in tracks:
                ct = _clean_track(t)
                if ct is None:
                    self._err("tracks 中存在缺少 rid 的条目")
                    return
                clean_tracks.append(ct)
            coll = data.get("collection") if isinstance(data.get("collection"), dict) else {}
            name = str(coll.get("name") or data.get("name") or "单曲合集").strip() or "单曲合集"
            album = {
                "albumid": "",
                "name": name,
                "artist": str(coll.get("artist") or ""),
                "cover": str(coll.get("cover") or ""),
            }

        running = _running_job()
        if running:
            self._json({"ok": False, "code": "BUSY",
                        "error": f"已有下载任务进行中（{running.title}），请等待完成或先取消。"},
                       409)
            return
        out_root = data.get("out_dir")
        if out_root:
            out_root = os.path.abspath(str(out_root))
        raw_q = data.get("quality")
        if raw_q is None or str(raw_q).strip() == "":
            quality = _default_quality()
        else:
            quality = str(raw_q)
        job = Job(album, clean_tracks,
                  quality=quality,
                  lyric=bool(data.get("lyric", True)),
                  overwrite=bool(data.get("overwrite", False)),
                  out_root=out_root, kind=kind)
        with JOBS_LOCK:
            JOBS[job.id] = job
        _prune_jobs()
        job.start()
        self._json({"ok": True, "job": job.snapshot()})


# ---------------------------------------------------------------------------
# Agent guide (served to UI + CLI + MCP)
# ---------------------------------------------------------------------------

def _python_exe_for_agent() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


_MCP_TOOLS = [
    {"name": "search_song", "desc": "搜索单曲，返回 rid / 歌名 / 歌手 / 专辑 / 时长 / 封面 / 可用音质"},
    {"name": "search_lyric", "desc": "按歌词片段（可加歌名/歌手提示）搜歌名，返回匹配歌曲、命中歌词行与匹配度"},
    {"name": "search_album", "desc": "按关键词搜索专辑，返回 albumid / 名称 / 歌手 / 年份 / 曲目数"},
    {"name": "get_album", "desc": "专辑详情 + 完整曲目列表（rid、曲名、歌手、时长、是否有无损）"},
    {"name": "download_song", "desc": "下载单曲（关键词或 rid），返回 job_id；可 wait=true 等完成"},
    {"name": "download_album", "desc": "下载专辑（整张或指定曲目，任务类型 album），返回 job_id；可 wait=true 等完成"},
    {"name": "get_job_status", "desc": "查询单曲/多曲/专辑任务进度与逐曲目状态；不传 job_id 返回最近任务"},
    {"name": "cancel_job", "desc": "取消下载任务"},
    {"name": "get_config", "desc": "读取下载目录、服务地址、当前活动任务与 CLI 入口"},
    {"name": "set_out_dir", "desc": "修改默认下载根目录"},
    {"name": "list_playlists", "desc": "列出播放列表摘要（id、名称、曲目数、已下载/待下载数）"},
    {"name": "get_playlist", "desc": "查看播放列表详情（前 30 条 + 各状态计数）"},
    {"name": "create_playlist", "desc": "新建播放列表（可同时带 items）"},
    {"name": "add_to_playlist", "desc": "向播放列表添加曲目（1–50 条，按 key 去重）"},
    {"name": "remove_from_playlist", "desc": "移除播放列表条目或清空（不删本地音频文件）"},
    {"name": "rename_playlist", "desc": "重命名播放列表"},
    {"name": "delete_playlist", "desc": "删除播放列表（调用前请先向用户确认；不删本地音频文件）"},
    {"name": "download_playlist", "desc": "整列表批量下载：待下载曲目建成 1 个 kind=songs 任务；返回 job_id 后轮询 get_job_status"},
]


def _agent_guide() -> dict:
    cfg = load_config_or_default()
    port = _current_port()
    base = f"http://127.0.0.1:{port}"
    return {
        "product": "Infinity Music Downloader",
        "product_zh": "无限音乐下载器",
        "app": APP_ID,
        "version": APP_VERSION,
        "http_base": base,
        "app_dir": str(APP_DIR),
        "mcp_entry": str(APP_DIR / "mcp_server.py"),
        "cli_entry": str(APP_DIR / "kwdl.py"),
        "out_dir": cfg["out_dir"],
        "mcp_config": {
            "mcpServers": {
                "kuwo-downloader": {
                    "command": _python_exe_for_agent(),
                    "args": [str(APP_DIR / "mcp_server.py")],
                }
            }
        },
        "mcp_tools": _MCP_TOOLS,
        "capabilities": [
            "音乐搜索与下载：按歌名/歌手搜索单曲，勾选后按音质下载音频与歌词，支持单曲或批量",
            "专辑搜索与下载：按专辑名/歌手/专辑 ID/链接搜索，查看曲目，整张或勾选下载",
            "按歌词搜歌名：输入歌词片段（可加歌名/歌手提示），匹配歌词并直接下载对应单曲",
            "下载管理与配置：统一任务队列、进度/取消/跳过已存在/音质降级、下载目录设置、多 Agent 共享状态",
            "本地播放与在线试听：原生 audio 自绘播放器（本地曲库 + 搜索/专辑/歌词结果行内试听），支持播放/暂停、进度拖动、上一首/下一首、音量、逐行歌词高亮与点击歌词行跳转；在线试听经后端代理流式播放，不落盘、不创建下载任务；播放器封面支持本地曲库 / 播放列表（同目录封面图 → 音频内嵌封面 → kuwo 远程兜底并缓存，GET /api/cover）",
            "AI 对话框（内部迭代 v1.4.0 起）：界面内置对话面板（vendored deep-chat），用户自备 OpenAI 兼容 API，通过工具调用（search_music / search_album / search_lyric / download_song / download_album / get_job_status）完成搜索、下载与任务查询；API Key 只存本机 config.json、永不下发前端",
            "播放列表（1.0.0）：用户自定义歌单，混合已下载本地曲目与待下载在线曲目；条目实时四态（downloaded/downloading/pending/missing）；支持新建/改名/加歌/移除/清空/排序/重排；整列表批量下载 = 1 个 kind=songs 任务（不设 20 首上限，文件夹=列表名）；AI 对话框另有 8 个播放列表工具（删/清/移除/批量下载需 confirm）",
        ],
        "assistant": {
            "engine": "deep-chat",
            "deep_chat_version": "2.5.1",
            "config": "/api/assistant/config",
            "chat": "/api/assistant/chat",
            "reset": "/api/assistant/reset",
            "models": "/api/assistant/models",
            "confirm": "/api/assistant/confirm",
            "sse_events": ["delta", "tool_call", "tool_result", "emotion", "done", "error", "confirm"],
            "tools": [
                {"name": "search_music", "args": ["keyword", "page?", "size?"], "desc": "搜索单曲"},
                {"name": "search_album", "args": ["keyword", "page?", "size?"], "desc": "搜索专辑"},
                {"name": "search_lyric", "args": ["q", "limit?"], "desc": "按歌词搜歌名"},
                {"name": "download_song", "args": ["rid", "name?", "artist?"], "desc": "创建单曲下载任务"},
                {"name": "download_album", "args": ["albumid", "name?", "artist?", "rids?"], "desc": "创建专辑下载任务（单次最多 20 首）"},
                {"name": "get_job_status", "args": ["id?"], "desc": "查询任务状态/最近任务"},
                {"name": "list_playlists", "args": [], "desc": "列出播放列表摘要"},
                {"name": "get_playlist", "args": ["id?", "name?"], "desc": "查看播放列表详情（前 30 条 + 各状态计数）"},
                {"name": "create_playlist", "args": ["name", "items?"], "desc": "新建播放列表（可同时带 items）"},
                {"name": "add_to_playlist", "args": ["playlist_id?", "name?", "items"], "desc": "向播放列表添加曲目（1–50 条）"},
                {"name": "remove_from_playlist", "args": ["id", "keys?", "all?"], "desc": "移除条目或清空列表（需确认）"},
                {"name": "rename_playlist", "args": ["id", "name"], "desc": "重命名播放列表"},
                {"name": "delete_playlist", "args": ["id"], "desc": "删除播放列表（需确认；不删本地文件）"},
                {"name": "download_playlist", "args": ["id"], "desc": "整列表批量下载（需确认；1 个 songs 任务）"},
            ],
            "api_key_note": "API Key 只保存在本机 config.json，永不下发给前端、日志或工具参数；请通过设置面板或 POST /api/assistant/config 写入",
        },
        "player": {
            "engine": "native",
            "library": "/api/library",
            "audio": "/api/audio?path=<相对路径>",
            "cover": "/api/cover?path=<相对路径> | /api/cover?rid=<rid>&name=<歌名>&artist=<歌手>",
            "lyric": "/api/lyric?path=<相对路径>",
            "stream": "/api/stream?rid=<rid>&quality=mp3_128",
            "online_lyric": "/api/lyric?rid=<rid>",
            "online_qualities": list(STREAM_QUALITIES),
            "formats": list(AUDIO_MIME.keys()),
            "range": "bytes=start-end / bytes=start- / bytes=-suffix → 206 Partial Content",
            "note": "本地 /api/audio 仅允许 out_dir 内相对路径；/api/stream 由后端代理上游音频，不暴露直链、不落盘、不创建 Job；不做下载完成自动入队",
        },
        "endpoints": [
            {"method": "GET", "path": "/api/search/song?keyword=<歌名或歌手>&page=1&size=12", "desc": "搜索单曲（含时长、封面、可下载音质）"},
            {"method": "GET", "path": "/api/search/lyric?q=<歌词片段或歌词+歌名/歌手>&limit=10", "desc": "按歌词搜歌名（返回命中歌词行、片段、匹配度）"},
            {"method": "GET", "path": "/api/search/album?keyword=<专辑名或歌手>&page=1&size=12", "desc": "搜索专辑（与旧 /api/album/search 对齐）"},
            {"method": "GET", "path": "/api/album?id=<专辑ID或链接>", "desc": "专辑详情与曲目列表"},
            {"method": "POST", "path": "/api/job", "desc": "创建下载任务：kind=song（单曲）/ songs（多曲批量）/ album（整张或勾选专辑）；quality 省略或为空时使用配置的 default_quality（auto|flac|mp3_320|mp3_128）",
             "body": {
                "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦", "cover": ""},
                "tracks": [{"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": True}],
                "quality": "auto", "lyric": True, "overwrite": False}},
            {"method": "GET", "path": "/api/job?id=<任务ID>", "desc": "查询任务进度（建议每 1s 轮询）"},
            {"method": "GET", "path": "/api/jobs", "desc": "最近任务列表"},
            {"method": "POST", "path": "/api/job/cancel", "desc": "取消任务", "body": {"id": "<任务ID>"}},
            {"method": "GET", "path": "/api/config", "desc": "读取配置（out_dir / port / default_quality；配置损坏时回退默认值并带 config_error；不含 assistant）"},
            {"method": "POST", "path": "/api/config", "desc": "修改默认下载目录与/或默认下载质量（两项均可单独提交；损坏的配置文件不会被覆盖；返回读回校验后的配置）", "body": {"out_dir": "E:\\Music\\InfinityMusicDownloader", "default_quality": "flac"}},
            {"method": "POST", "path": "/api/browse-folder", "desc": "弹出系统文件夹选择框", "body": {"current": "当前目录"}},
            {"method": "POST", "path": "/api/open-folder", "desc": "打开下载目录", "body": {"id": "<任务ID>"}},
            {"method": "POST", "path": "/api/shutdown", "desc": "退出本地服务"},
            {"method": "GET", "path": "/api/ping", "desc": "健康检查与服务识别"},
            {"method": "GET", "path": "/api/library", "desc": "列出本地曲库（out_dir 下已存在的音频及同名 .lrc 状态；仅相对路径）"},
            {"method": "GET", "path": "/api/audio?path=<相对路径>", "desc": "流式返回本地音频；支持 HTTP Range/206 seek，仅允许 out_dir 内音频"},
            {"method": "GET", "path": "/api/cover?path=<相对路径> | /api/cover?rid=<rid>&name=<歌名>&artist=<歌手>", "desc": "专辑封面（本地曲库 / 播放列表）：同目录封面图 → 音频内嵌封面 → kuwo 远程兜底并缓存（desktop/cover_cache/）；无封面 404；仅允许 out_dir 内音频路径"},
            {"method": "GET", "path": "/api/lyric?path=<相对音频路径>", "desc": "返回同名 .lrc 歌词（text/plain; charset=utf-8；无歌词返回空串）"},
            {"method": "GET", "path": "/api/stream?rid=<rid>&quality=mp3_128", "desc": "在线试听代理：后端解析直链并流式转发（支持 Range/206/HEAD；quality=mp3_128|mp3_320|flac）；不落盘、不建 Job、不暴露直链"},
            {"method": "GET", "path": "/api/lyric?rid=<rid>", "desc": "在线歌词：复用 kuwo.get_lyric(rid) 返回 LRC 文本；无歌词返回空串"},
            {"method": "GET", "path": "/api/assistant/config", "desc": "读取 AI 助手配置状态（configured/base_url/model/has_key；永不返回 api_key）"},
            {"method": "POST", "path": "/api/assistant/config", "desc": "保存 AI 助手配置（base_url/api_key/model/clear_key）；api_key 省略或空串保留原值",
             "body": {"base_url": "https://api.example.com/v1", "api_key": "<留空保持不变>", "model": "<模型名>"}},
            {"method": "POST", "path": "/api/assistant/chat", "desc": "AI 对话（SSE：delta/tool_call/tool_result/emotion/done/error，seq 自增；history 由服务端按会话 id 维护）",
             "body": {"id": "<会话id>", "message": "<用户消息>"}},
            {"method": "POST", "path": "/api/assistant/reset", "desc": "清空该会话的服务端内存历史（id 不存在也返回 ok）", "body": {"id": "<会话id>"}},
            {"method": "POST", "path": "/api/assistant/models", "desc": "用已保存配置向 OpenAI 兼容上游拉取模型列表（白名单字段 id/owned_by/tool_call）", "body": {}},
            {"method": "POST", "path": "/api/assistant/confirm", "desc": "确认/拒绝挂起的 confirm（批准才执行需确认的播放列表工具）",
             "body": {"id": "<会话id>", "confirm_id": "cf_xxxxxxxx", "approve": True}},
            {"method": "GET", "path": "/api/playlists", "desc": "播放列表摘要列表（按 created_at 倒序；不含 items）"},
            {"method": "POST", "path": "/api/playlists", "desc": "新建播放列表", "body": {"name": "深夜"}},
            {"method": "GET", "path": "/api/playlist?id=<播放列表id>", "desc": "播放列表详情（含 items 与四态 state）"},
            {"method": "POST", "path": "/api/playlist/rename", "desc": "重命名播放列表", "body": {"id": "<id>", "name": "新名字"}},
            {"method": "POST", "path": "/api/playlist/delete", "desc": "删除播放列表（不删本地音频文件）", "body": {"id": "<id>"}},
            {"method": "POST", "path": "/api/playlist/add", "desc": "向播放列表添加条目（rid 去重；path 必须是曲库内相对路径）",
             "body": {"id": "<id>", "items": [{"rid": "228908", "name": "晴天", "artist": "周杰伦"}]}},
            {"method": "POST", "path": "/api/playlist/remove", "desc": "移除指定 key/rid 的条目", "body": {"id": "<id>", "keys": ["228908"]}},
            {"method": "POST", "path": "/api/playlist/clear", "desc": "清空条目（保留列表与 sort）", "body": {"id": "<id>"}},
            {"method": "POST", "path": "/api/playlist/sort", "desc": "排序（added/title/artist/manual，dir asc|desc）并立即落盘",
             "body": {"id": "<id>", "mode": "title", "dir": "asc"}},
            {"method": "POST", "path": "/api/playlist/reorder", "desc": "按 keys 全排列重排并置 sort=manual", "body": {"id": "<id>", "keys": ["228908", "228909"]}},
            {"method": "POST", "path": "/api/playlist/download", "desc": "把待下载曲目建成 1 个 kind=songs 任务（无 20 首上限；跳过已下载/下载中）", "body": {"id": "<id>"}},
        ],
        "playlists": {
            "endpoints": [
                "GET /api/playlists", "POST /api/playlists", "GET /api/playlist?id=<id>",
                "POST /api/playlist/rename", "POST /api/playlist/delete", "POST /api/playlist/add",
                "POST /api/playlist/remove", "POST /api/playlist/clear", "POST /api/playlist/sort",
                "POST /api/playlist/reorder", "POST /api/playlist/download",
            ],
            "max_playlists": 50,
            "max_items": 500,
            "states": ["downloaded", "downloading", "pending", "missing"],
        },
        "job_examples": {
            "song": {
                "kind": "song",
                "song": {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": True},
                "quality": "auto", "lyric": True, "overwrite": False,
            },
            "songs": {
                "kind": "songs",
                "collection": {"name": "单曲合集", "artist": ""},
                "tracks": [{"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": True}],
                "quality": "auto", "lyric": True, "overwrite": False,
            },
            "album": {
                "kind": "album",
                "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦"},
                "tracks": [{"rid": "228908", "name": "晴天", "artist": "周杰伦", "no": 3}],
                "quality": "auto", "lyric": True, "overwrite": False,
            },
        },
        "cli_examples": [
            "python imd.py ping --json",
            "python imd.py song-search \"晴天\" --json",
            "python imd.py song-download 228908 --quality auto --wait --json",
            "python imd.py lyric-search \"从前从前有个人爱你很久\" --json",
            "python imd.py album-search \"叶惠美\" --json",
            "python imd.py album 1293 --json",
            "python imd.py album-download 1293 --quality auto --lyric --wait --json",
            "python imd.py jobs --json",
            "python imd.py guide --json",
        ],
        "quality_values": list(kuwo.QUALITY_PREFS),
    }


_CURRENT_PORT = DEFAULT_PORT
_SHUTDOWN_HOOK = None  # set by main(); HTTP /api/shutdown 通过它优雅退出（不再 os._exit 硬杀）
_WINDOW_REF = None  # pywebview window（--desktop 时由 launcher 回填），供 /api/shutdown 关闭窗口
_SHUTDOWN_ONCE = False  # 幂等保护：/api/shutdown 与窗口 closing 事件会各触发一次，只允许执行一条关闭路径
import threading as _threading  # noqa: E402
_SHUTDOWN_LOCK = _threading.Lock()


def _current_port() -> int:
    return _CURRENT_PORT


def _graceful_shutdown() -> None:
    """优雅退出：停止服务循环（由 /api/shutdown 或窗口关闭事件触发）；落盘已在各保存路径即时完成。
    幂等：同一次退出可能由 /api/shutdown 的计时器与窗口 closing 事件先后触发，只有第一次执行关闭动作，
    避免重复 destroy/Close 造成的 .NET 异常（WinForms 默认会把未处理异常弹成「Microsoft .NET Framework」对话框）。"""
    global _SHUTDOWN_ONCE
    with _SHUTDOWN_LOCK:
        if _SHUTDOWN_ONCE:
            return
        _SHUTDOWN_ONCE = True
    hook = _SHUTDOWN_HOOK
    if callable(hook):
        try:
            hook()
        except Exception:  # noqa: BLE001
            logging.exception("graceful shutdown hook failed")
    closer = globals().get("_WINDOW_CLOSE_ASYNC")
    if callable(closer) and _WINDOW_REF is not None:
        try:
            closer()
        except Exception:  # noqa: BLE001
            logging.exception("desktop window close dispatch failed")


def _flush_config_on_exit() -> None:
    """退出前兜底：仅当配置文件可读且可解析时做一次原子落盘确认（不覆盖损坏配置）。"""
    try:
        if CONFIG_PATH.exists():
            cfg = load_config()  # strict: 损坏会抛 ConfigError，不覆盖
            save_config_updates({"out_dir": cfg["out_dir"], "port": cfg["port"],
                                 "default_quality": cfg["default_quality"]})
    except _cfg_store.ConfigError as e:
        logging.warning("skip config flush on exit: %s", e)
    except Exception:  # noqa: BLE001
        logging.exception("config flush on exit failed")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # Windows: ensure a second instance fails to bind


def _probe_app(port: int) -> str:
    """返回该端口上本地服务的 app 标识；无响应或非本工具返回空串。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.6) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return str(data.get("app") or "")
    except Exception:  # noqa: BLE001
        return ""


def _is_our_app(port: int) -> bool:
    return _probe_app(port) == APP_ID


def _retire_legacy_app(port: int) -> bool:
    """旧版空闲实例平滑退出，避免升级后新旧两个后端并存；有活动任务时拒绝抢占。"""
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/api/jobs", timeout=1.5) as r:
            jobs = json.loads(r.read().decode("utf-8", "replace")).get("jobs") or []
        active = [j for j in jobs if j.get("status") in ("queued", "running")]
        if active:
            print("检测到旧版本服务仍在执行下载任务，请等待完成或取消任务并退出旧版后重试（不会同时启动两个后端）。")
            return False
        req = urllib.request.Request(
            base + "/api/shutdown", data=b"{}",
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=2).read()
    except Exception:  # noqa: BLE001
        return False
    deadline = time.time() + 4.0
    while time.time() < deadline:
        if _probe_app(port) != LEGACY_APP_IDS[0] and _probe_app(port) != APP_ID:
            return True
        time.sleep(0.15)
    return False


def main(argv: list[str] | None = None) -> int:
    global _CURRENT_PORT, _SHUTDOWN_HOOK, _SHUTDOWN_ONCE
    _SHUTDOWN_ONCE = False
    _ensure_stdio()
    _setup_logging()
    parser = argparse.ArgumentParser(description="Infinity Music Downloader local server")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true", default=False, help="start browser on launch")
    parser.add_argument("--desktop", action="store_true", default=False,
                        help="start independent desktop window (pywebview/WebView2, fallback to browser)")
    parser.add_argument("--no-open", action="store_true", default=False)
    args = parser.parse_args(argv)
    # 打包后的 exe：双击（无参数）默认用 A 方案独立窗口；--no-open / --open / --desktop 显式行为不变。
    # 源码态 `python desktop/server.py` 仍保持“只起服务、不弹窗”的原行为。
    if getattr(sys, "frozen", False) and not args.desktop and not args.no_open and not args.open:
        args.desktop = True
    # 启动读配置：损坏/占用时不静默回默认，而是记录警告并短暂等待后重试；持续失败仍提示用户
    cfg = None
    for attempt in range(3):
        try:
            cfg = load_config()
            break
        except _cfg_store.ConfigError as e:
            logging.warning("config load failed (attempt %d): %s", attempt + 1, e)
            if attempt < 2:
                time.sleep(0.3)
    if cfg is None:
        try:
            cfg = load_config_or_default()
        except Exception:  # noqa: BLE001
            cfg = {"out_dir": _default_out_dir(), "port": DEFAULT_PORT, "default_quality": "auto"}
        logging.warning("startup uses defaults (config unreadable); config file is kept intact")
    base_port = args.port or int(cfg.get("port") or DEFAULT_PORT)

    srv: LocalServer | None = None
    port = base_port
    for candidate in range(base_port, base_port + 30):
        app = _probe_app(candidate)
        if app == APP_ID:
            url = f"http://127.0.0.1:{candidate}/"
            logging.info("already running at %s", url)
            print("Infinity Music Downloader already running:", url)
            if not args.no_open:
                if args.desktop:
                    from launcher import launch_desktop  # noqa: PLC0415
                    launch_desktop(url)
                else:
                    webbrowser.open(url)
            return 0
        if app in LEGACY_APP_IDS:
            logging.info("retiring legacy instance on port %s", candidate)
            if not _retire_legacy_app(candidate):
                return 1
        try:
            srv = LocalServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if srv is None:
        print("ERROR: no free port in range", base_port, base_port + 30)
        return 1

    _CURRENT_PORT = port
    if port != base_port:
        try:
            save_config_updates({"port": port})
        except _cfg_store.ConfigError as e:
            logging.warning("port change not persisted: %s", e)
    url = f"http://127.0.0.1:{port}/"
    print(f"Infinity Music Downloader v{APP_VERSION} listening on {url}")
    logging.info("listening on %s", url)

    # 任何路径的退出都走同一套优雅关闭：shutdown 循环 → server_close → 配置落盘兜底
    def _stop_loop() -> None:
        try:
            srv.shutdown()
        except Exception:  # noqa: BLE001
            pass

    _SHUTDOWN_HOOK = _stop_loop
    if args.desktop and not args.no_open:
        from launcher import launch_desktop  # noqa: PLC0415

        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True).start()

        def _on_window_closed() -> None:
            _graceful_shutdown()

        # 关闭窗口只走一条路径：向窗口句柄 PostMessage(WM_CLOSE)，让 WinForms 自己走标准 Close 流程
        # （触发 FormClosing/on_closed → _graceful_shutdown，已由 _SHUTDOWN_ONCE 保证幂等）。
        # 不再从后台线程调用 win.destroy()：pywebview 的 destroy 内部用阻塞式 Invoke 调 Close，
        # 若此时 GUI 线程正在 FormClosing 回调里等本线程的锁，会在 WinForms 回调中抛未处理异常，
        # 被 .NET 默认异常处理弹成「Microsoft .NET Framework」对话框（是否出现取决于线程时序，所以时有时无）。
        def _close_window_async() -> None:
            try:
                win = _WINDOW_REF
                native = getattr(win, "native", None) if win is not None else None
                hwnd = getattr(native, "Handle", None) if native is not None else None
                if hwnd:
                    import ctypes  # noqa: PLC0415
                    # window.native.Handle 是 .NET IntPtr（pythonnet），可能是句柄值（int）或 IntPtr 对象
                    hwnd_val = hwnd.ToInt64() if hasattr(hwnd, "ToInt64") else int(hwnd)
                    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd_val), 0x0010, 0, 0)
            except Exception:  # noqa: BLE001
                logging.exception("desktop window WM_CLOSE failed")

        def _on_window_closed_async() -> None:
            threading.Thread(target=_close_window_async, daemon=True).start()

        # launch_desktop 接 on_closed 仅在用户关闭窗口时触发；这里把 _graceful_shutdown 的“关窗口兜底”
        # 交给 _close_window_async 在独立线程执行（不让 HTTP 线程阻塞在 WinForms Invoke）。
        globals()["_WINDOW_CLOSE_ASYNC"] = _on_window_closed_async
        launch_desktop(url, on_closed=_on_window_closed)
        _stop_loop()
        try:
            srv.server_close()
        except Exception:  # noqa: BLE001
            pass
        _flush_config_on_exit()
        return 0
    if args.open and not args.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        _stop_loop()
        try:
            srv.server_close()
        except Exception:  # noqa: BLE001
            pass
        _flush_config_on_exit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
