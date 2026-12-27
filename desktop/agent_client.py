"""Shared client for kwdl.py (CLI) and mcp_server.py (MCP): talks to the local HTTP service.

The HTTP service (server.py) owns all download jobs, so both the web UI and any agent
see the same task state. If the service is not running, it is started in the background.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
DEFAULT_PORT = 8765
APP_ID = "infinity-music-downloader"
LEGACY_APP_IDS = ("kuwo-album-downloader",)


class ServiceError(Exception):
    def __init__(self, message: str, code: str | None = None, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


def _read_port() -> int:
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return int(cfg.get("port") or DEFAULT_PORT)
    except Exception:  # noqa: BLE001
        return DEFAULT_PORT


def _probe_app(port: int, timeout: float = 0.6) -> str:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
            return str(data.get("app") or "")
    except Exception:  # noqa: BLE001
        return ""


def _ping(port: int, timeout: float = 0.6) -> bool:
    return _probe_app(port, timeout) == APP_ID


def python_exe() -> str:
    """Prefer python.exe over pythonw.exe (stdio MCP needs real stdio handles)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def _spawn_server() -> None:
    args = [python_exe(), str(APP_DIR / "server.py"), "--no-open"]
    kwargs = dict(cwd=str(APP_DIR), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL, close_fds=True)
    if os.name == "nt":
        # DETACHED_PROCESS | CREATE_NO_WINDOW : survive the caller's exit, no console window
        kwargs["creationflags"] = 0x00000008 | 0x08000000
    subprocess.Popen(args, **kwargs)  # noqa: S603


def _find_running_port() -> int | None:
    """Find our service across the port fallback range so all agents share one backend."""
    base = _read_port()
    candidates = [base] + [p for p in range(DEFAULT_PORT, DEFAULT_PORT + 31) if p != base]
    for port in candidates:
        if _ping(port, 0.4):
            return port
    return None


def ensure_server(wait: float = 15.0) -> str:
    """Return base URL of a running service, starting it in the background if needed."""
    port = _find_running_port()
    if port is not None:
        return f"http://127.0.0.1:{port}"
    # 旧版实例正在执行任务时，新服务会拒绝抢占；给出明确提示而不是长时间空等。
    for legacy_port in range(DEFAULT_PORT, DEFAULT_PORT + 31):
        if _probe_app(legacy_port, 0.25) in LEGACY_APP_IDS:
            try:
                jobs = get("/api/jobs", base=f"http://127.0.0.1:{legacy_port}", timeout=1.5).get("jobs") or []
                if any(j.get("status") in ("queued", "running") for j in jobs):
                    raise ServiceError("检测到旧版本服务仍在执行下载任务，请等待完成或取消任务并退出旧版后重试（不会同时启动两个后端）")
            except ServiceError:
                raise
            except Exception:  # noqa: BLE001
                pass
            break
    _spawn_server()
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.25)
        port = _find_running_port()
        if port is not None:
            return f"http://127.0.0.1:{port}"
    raise ServiceError("无法启动本地下载服务，请手动双击「启动.bat」后重试")


def request(method: str, path: str, body: dict | None = None, base: str | None = None,
            timeout: float = 30, retries: int = 2) -> dict:
    """Call the local JSON API. Raises ServiceError on failure."""
    base = base or ensure_server()
    url = base + path
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    last: Exception | None = None
    for _attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as he:
                raw = he.read().decode("utf-8", "replace")
                try:
                    payload = json.loads(raw)
                except Exception:  # noqa: BLE001
                    payload = {"ok": False, "error": f"HTTP {he.code}"}
                raise ServiceError(payload.get("error") or f"HTTP {he.code}",
                                   payload.get("code"), he.code) from None
        except ServiceError:
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError, ValueError) as e:
            last = e
            try:
                base = ensure_server()
                url = base + path
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
    raise ServiceError(f"本地服务请求失败: {last}")


def get(path: str, **kw) -> dict:
    return request("GET", path, **kw)


def post(path: str, body: dict | None = None, **kw) -> dict:
    return request("POST", path, body if body is not None else {}, **kw)


def quote(s: str) -> str:
    return urllib.parse.quote(str(s), safe="")


def resolve_album(ref: str) -> dict:
    """Resolve an album reference: kuwo URL / album id -> album detail; otherwise keyword search."""
    ref = str(ref or "").strip()
    if not ref:
        raise ServiceError("album 不能为空")
    if re.search(r"album_detail/\d+|albumId=\d+", ref) or re.fullmatch(r"\d{2,}", ref):
        return get("/api/album?id=" + quote(ref))
    found = get("/api/album/search?q=" + quote(ref) + "&size=5")
    albums = found.get("albums") or []
    if not albums:
        raise ServiceError(f"没有找到专辑：{ref}")
    detail = get("/api/album?id=" + quote(albums[0]["albumid"]))
    detail["matched_by"] = "keyword_search"
    return detail


def select_tracks(tracks: list[dict], indexes: list[int] | None = None,
                  rids: list[str] | None = None) -> list[dict]:
    """Filter album tracks by 1-based indexes and/or rids. Defaults to all tracks."""
    out = tracks
    if indexes:
        wanted = set()
        for i in indexes:
            if i < 1 or i > len(tracks):
                raise ServiceError(f"曲目序号 {i} 超出范围（1-{len(tracks)}）")
            wanted.add(i)
        out = [t for pos, t in enumerate(tracks, 1) if pos in wanted]
    if rids:
        wanted_rids = {str(r) for r in rids}
        out = [t for t in out if str(t["rid"]) in wanted_rids]
    if not out:
        raise ServiceError("筛选后没有可下载的曲目")
    # keep the original album position so partial downloads are still numbered 03, 05, ...
    pos_map = {id(t): pos for pos, t in enumerate(tracks, 1)}
    annotated = []
    for t in out:
        nt = dict(t)
        if not nt.get("no"):
            nt["no"] = pos_map.get(id(t), len(annotated) + 1)
        annotated.append(nt)
    return annotated


def job_payload(album: dict, tracks: list[dict], quality: str = "auto", lyric: bool = True,
                overwrite: bool = False, out_dir: str | None = None,
                kind: str = "album", collection: dict | None = None) -> dict:
    """构造 /api/job 请求体。kind=album 保持旧格式；song/songs 使用 v1.1 统一任务格式。"""
    def _track(t: dict, include_no: bool = False) -> dict:
        item = {
            "rid": str(t.get("rid")),
            "name": t.get("name") or t.get("title") or "",
            "artist": t.get("artist", ""),
            "duration": int(float(t.get("duration") or 0)),
            "has_lossless": t.get("has_lossless") if isinstance(t.get("has_lossless"), bool) else None,
            "cover": t.get("cover", ""),
        }
        if include_no:
            item["no"] = int(t.get("no")) if str(t.get("no") or "").isdigit() else None
        return item

    if kind == "song":
        body = {"kind": "song", "song": _track(tracks[0]) if tracks else {}}
    elif kind == "songs":
        coll = collection or {}
        body = {
            "kind": "songs",
            "collection": {"name": coll.get("name") or "单曲合集",
                           "artist": coll.get("artist") or "",
                           "cover": coll.get("cover") or ""},
            "tracks": [_track(t) for t in tracks],
        }
    else:
        body = {
            "kind": "album",
            "album": {"albumid": album.get("albumid", ""), "name": album.get("name", ""),
                      "artist": album.get("artist", ""), "cover": album.get("cover", "")},
            "tracks": [_track(t, include_no=True) for t in tracks],
        }
    body.update({"quality": quality, "lyric": bool(lyric), "overwrite": bool(overwrite)})
    if out_dir:
        body["out_dir"] = out_dir
    return body


def start_job(body: dict) -> dict:
    res = post("/api/job", body)
    return res["job"]


def wait_job(job_id: str, timeout: float = 900.0, interval: float = 1.0, on_tick=None) -> dict:
    """Block until the job finishes (or timeout). Returns the last snapshot."""
    deadline = time.time() + timeout
    while True:
        snap = get("/api/job?id=" + quote(job_id))["job"]
        if on_tick:
            try:
                on_tick(snap)
            except Exception:  # noqa: BLE001
                pass
        if snap["status"] not in ("queued", "running"):
            return snap
        if time.time() > deadline:
            return snap
        time.sleep(interval)
