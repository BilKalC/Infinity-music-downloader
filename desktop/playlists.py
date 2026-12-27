#!/usr/bin/env python3
"""播放列表存储层（1.0.0-beta.2）。

运行期数据保存在 `desktop/playlists.json`（与 `config.json` 同目录）。
本模块只做「读文件 → 校验/修改 → 原子写」，不依赖 server.py；
状态（downloaded/downloading/pending/missing）由 server.py 实时计算。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PLAYLISTS_PATH = APP_DIR / "playlists.json"
PLAYLISTS_LOCK = threading.RLock()

PLAYLISTS_VERSION = 1
MAX_PLAYLISTS = 50
MAX_ITEMS = 500
MAX_NAME = 40
VALID_SOURCES = ("search", "library", "assistant")
VALID_SORT_MODES = ("added", "title", "artist", "manual")


class PlaylistError(Exception):
    """播放列表校验错误（带 HTTP 状态码；消息为中文）。"""

    def __init__(self, message: str, status: int = 400, code: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _now() -> int:
    return int(time.time())


def empty_store() -> dict:
    return {"version": PLAYLISTS_VERSION, "playlists": []}


# ---------------------------------------------------------------------------
# storage: load / save (atomic) / corrupt backup
# ---------------------------------------------------------------------------

def _backup_bad(path: Path) -> None:
    """把损坏的 playlists.json 改名备份（playlists.json.bad-<ts>），不抛异常。"""
    try:
        base = f"{path.name}.bad-{int(time.time())}"
        target = path.with_name(base)
        i = 1
        while target.exists():
            target = path.with_name(f"{base}-{i}")
            i += 1
        os.replace(str(path), str(target))
    except OSError:
        pass


def _normalize_loaded(data: object) -> dict | None:
    """校验文件结构；不符返回 None（调用方按坏文件处理）。"""
    if not isinstance(data, dict):
        return None
    pls = data.get("playlists")
    if not isinstance(pls, list):
        return None
    out: list[dict] = []
    for pl in pls:
        if not isinstance(pl, dict):
            return None
        pid = pl.get("id")
        name = pl.get("name")
        if not isinstance(pid, str) or not pid or not isinstance(name, str):
            return None
        try:
            created_at = int(pl.get("created_at") or 0)
            updated_at = int(pl.get("updated_at") or created_at or 0)
        except (TypeError, ValueError):
            created_at = updated_at = 0
        sort = pl.get("sort") if isinstance(pl.get("sort"), dict) else {}
        mode = sort.get("mode") if sort.get("mode") in VALID_SORT_MODES else "added"
        sdir = sort.get("dir") if sort.get("dir") in ("asc", "desc") else "asc"
        raw_items = pl.get("items") if isinstance(pl.get("items"), list) else []
        items: list[dict] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            if not (str(it.get("rid") or "").strip() or str(it.get("path") or "").strip()):
                continue
            items.append({
                "rid": str(it.get("rid") or "").strip(),
                "path": str(it.get("path") or ""),
                "name": str(it.get("name") or ""),
                "artist": str(it.get("artist") or ""),
                "album": str(it.get("album") or ""),
                "duration": int(it.get("duration") or 0) if str(it.get("duration") or "0").lstrip("-").isdigit() else 0,
                "has_lossless": it.get("has_lossless") if isinstance(it.get("has_lossless"), bool) else None,
                "added_at": int(it.get("added_at") or 0) if str(it.get("added_at") or "0").isdigit() else 0,
                "source": it.get("source") if it.get("source") in VALID_SOURCES else "search",
            })
        out.append({
            "id": pid, "name": name,
            "created_at": created_at, "updated_at": updated_at,
            "sort": {"mode": mode, "dir": sdir},
            "items": items,
        })
    return {"version": PLAYLISTS_VERSION, "playlists": out}


def load_store(path: str | os.PathLike | None = None) -> dict:
    """读取 store（损坏/结构不符 → 坏文件改名备份后按空数据继续，绝不抛）。"""
    p = Path(path) if path is not None else PLAYLISTS_PATH
    with PLAYLISTS_LOCK:
        if not p.exists():
            return empty_store()
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:  # noqa: BLE001
            _backup_bad(p)
            return empty_store()
        norm = _normalize_loaded(data)
        if norm is None:
            _backup_bad(p)
            return empty_store()
        return norm


def save_store(store: dict, path: str | os.PathLike | None = None) -> None:
    """原子写：临时文件 playlists.json.tmp → os.replace。"""
    p = Path(path) if path is not None else PLAYLISTS_PATH
    with PLAYLISTS_LOCK:
        store["version"] = PLAYLISTS_VERSION
        tmp = str(p) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, str(p))


# ---------------------------------------------------------------------------
# validation / normalization helpers
# ---------------------------------------------------------------------------

def validate_name(raw: object) -> str:
    """name: strip 后 1–40 字；含控制字符 → 400。"""
    if not isinstance(raw, str):
        raise PlaylistError("播放列表名称必须是字符串")
    if any(ord(ch) < 0x20 for ch in raw):
        raise PlaylistError("播放列表名称不能包含控制字符")
    name = raw.strip()
    if not name:
        raise PlaylistError("播放列表名称不能为空")
    if len(name) > MAX_NAME:
        raise PlaylistError(f"播放列表名称最多 {MAX_NAME} 个字")
    return name


def clean_path(raw: object) -> str:
    """规范化相对路径：\\ → /、去首尾 /；拒绝绝对路径/盘符/..。空值返回 ""。"""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise PlaylistError("path 必须是字符串")
    p = raw.strip().replace("\\", "/")
    if not p:
        return ""
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise PlaylistError("非法路径：必须使用下载目录内的相对路径")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts) or any(":" in x for x in parts):
        raise PlaylistError("非法路径：禁止目录穿越")
    return "/".join(parts)


def item_key(item: dict) -> str:
    """去重主键：有 rid 用 rid；否则 local:<path>。"""
    rid = str(item.get("rid") or "").strip()
    if rid:
        return rid
    p = str(item.get("path") or "").replace("\\", "/").strip("/")
    return ("local:" + p) if p else ""


def _as_str(v: object, limit: int = 200) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return ""
    return str(v).strip()[:limit]


def _as_int(v: object, default: int = 0) -> int:
    try:
        return max(0, int(float(v)))
    except (TypeError, ValueError):
        return default


def normalize_add_item(raw: object, index: int, valid_paths: set[str]) -> dict:
    """校验并规范化 add 的一条入参（index 从 1 起，用于中文报错）。"""
    if not isinstance(raw, dict):
        raise PlaylistError(f"第 {index} 条条目格式非法（必须是对象）")
    rid = _as_str(raw.get("rid"), 100)
    raw_path = raw.get("path")
    try:
        path = clean_path(raw_path) if raw_path not in (None, "") else ""
    except PlaylistError as e:
        raise PlaylistError(f"第 {index} 条 {e.message}") from None
    if not rid and not path:
        raise PlaylistError(f"第 {index} 条条目必须提供 rid 或 path")
    if path and path not in valid_paths:
        raise PlaylistError(f"第 {index} 条 path 不在本地曲库中")
    source = raw.get("source")
    if source not in VALID_SOURCES:
        source = "search"
    hl = raw.get("has_lossless")
    return {
        "rid": rid,
        "path": path,
        "name": _as_str(raw.get("name")),
        "artist": _as_str(raw.get("artist")),
        "album": _as_str(raw.get("album")),
        "duration": _as_int(raw.get("duration")),
        "has_lossless": hl if isinstance(hl, bool) else None,
        "added_at": 0,  # 由 add_items 统一填
        "source": source,
    }


# ---------------------------------------------------------------------------
# playlist object helpers
# ---------------------------------------------------------------------------

def find_playlist(store: dict, pid: object) -> dict | None:
    if not isinstance(pid, str) or not pid:
        return None
    for pl in store.get("playlists") or []:
        if pl.get("id") == pid:
            return pl
    return None


def new_playlist(name: str) -> dict:
    now = _now()
    return {
        "id": "pl_" + uuid.uuid4().hex[:8],
        "name": name,
        "created_at": now,
        "updated_at": now,
        "sort": {"mode": "added", "dir": "asc"},
        "items": [],
    }


def add_items(pl: dict, raw_items: list, valid_paths: set[str]) -> tuple[int, list[dict]]:
    """校验 + 去重 + 追加；返回 (added, skipped)。可能抛 PlaylistError（整批拒绝）。"""
    if not isinstance(raw_items, list) or not raw_items:
        raise PlaylistError("items 必须是非空数组")
    if len(raw_items) > MAX_ITEMS:
        raise PlaylistError(f"单次最多添加 {MAX_ITEMS} 首")
    normed: list[dict] = []
    for i, raw in enumerate(raw_items, 1):
        normed.append(normalize_add_item(raw, i, valid_paths))
    existing = {item_key(it) for it in pl.get("items") or []}
    existing.discard("")
    seen: set[str] = set()
    accepted: list[dict] = []
    skipped: list[dict] = []
    for it in normed:
        k = item_key(it)
        if k in existing or k in seen:
            skipped.append({"key": k, "reason": "duplicate"})
            continue
        seen.add(k)
        accepted.append(it)
    cur = len(pl.get("items") or [])
    if cur + len(accepted) > MAX_ITEMS:
        raise PlaylistError(
            f"播放列表最多 {MAX_ITEMS} 首，当前 {cur} 首，本次最多还能加 {max(0, MAX_ITEMS - cur)} 首")
    now = _now()
    for it in accepted:
        it["added_at"] = now
        pl.setdefault("items", []).append(it)
    if accepted:
        pl["updated_at"] = now
    return len(accepted), skipped


def sort_items(items: list[dict], mode: str, direction: str = "asc") -> list[dict]:
    """按规格排序（返回新列表，不改入参）。"""
    if mode == "manual":
        return list(items)
    if mode == "added":
        key = lambda it: (int(it.get("added_at") or 0), item_key(it))  # noqa: E731
    elif mode == "title":
        key = lambda it: (str(it.get("name") or "").casefold(),  # noqa: E731
                          int(it.get("added_at") or 0), item_key(it))
    elif mode == "artist":
        key = lambda it: (str(it.get("artist") or "").casefold(),  # noqa: E731
                          str(it.get("name") or "").casefold(),
                          int(it.get("added_at") or 0), item_key(it))
    else:
        raise PlaylistError("不支持的排序方式")
    return sorted(items, key=key, reverse=(direction == "desc"))


def apply_done_paths(pairs: list[tuple[str, str]], path: str | os.PathLike | None = None) -> bool:
    """下载完成后回写 path：pairs = [(rid, 相对路径), ...]。有变化才落盘。"""
    if not pairs:
        return False
    with PLAYLISTS_LOCK:
        store = load_store(path)
        wanted: dict[str, str] = {}
        for rid, rel in pairs:
            rid = str(rid or "").strip()
            rel = str(rel or "").replace("\\", "/").strip("/")
            if rid and rel:
                wanted[rid] = rel
        if not wanted:
            return False
        changed = False
        now = _now()
        for pl in store.get("playlists") or []:
            touched = False
            for it in pl.get("items") or []:
                rid = str(it.get("rid") or "").strip()
                if not rid or rid not in wanted:
                    continue
                rel = wanted[rid]
                cur = str(it.get("path") or "")
                if cur == "" or cur == rel:
                    if cur != rel:
                        it["path"] = rel
                        changed = True
                        touched = True
            if touched:
                pl["updated_at"] = now
        if changed:
            save_store(store, path)
        return changed
