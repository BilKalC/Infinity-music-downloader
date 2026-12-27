#!/usr/bin/env python3
"""Infinity Music Downloader（无限音乐下载器）MCP server (stdio, newline-delimited JSON-RPC 2.0).

Exposes the local music downloader to MCP-capable agents (WorkBuddy, dsh, ...).
Five capabilities: music search & download, album search & download, lyric search
(find a song by its lyrics), download management / configuration, and playlists
(user-defined song lists mixing downloaded and pending tracks).
All search and download work is delegated to the local HTTP service (server.py) so tasks
started by an agent are visible in the web UI too. Standard library only.
"""
from __future__ import annotations

import json
import logging
import sys
import traceback
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import agent_client as ac  # noqa: E402

APP_NAME = "infinity-music-downloader"
APP_TITLE = "Infinity Music Downloader（无限音乐下载器）"
APP_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"

try:
    (APP_DIR / "logs").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(APP_DIR / "logs" / "mcp.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
except Exception:  # noqa: BLE001
    logging.basicConfig(level=logging.CRITICAL)

QUALITY_ENUM = ["auto", "flac", "mp3_320", "mp3_128"]
JOB_KINDS = ("album", "song", "songs")


class ToolError(Exception):
    pass


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _clamp_limit(value, default: int = 10, low: int = 1, high: int = 30) -> int:
    if value is None or value == "":
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ToolError(f"limit 必须是 {low}-{high} 的整数")
    return max(low, min(high, n))


def _job_kind(snap: dict) -> str:
    kind = snap.get("kind")
    return kind if kind in JOB_KINDS else "album"


def _job_title(snap: dict) -> str:
    """Display title: prefer job.title (new backend), fall back to album.name for old snapshots."""
    title = str(snap.get("title") or "").strip()
    if title:
        return title
    album = snap.get("album") or {}
    name = str(album.get("name") or "").strip()
    artist = str(album.get("artist") or "").strip()
    if name and artist:
        return f"{name} - {artist}"
    return name or artist or str(snap.get("id") or "")


def _normalize_song(song: dict) -> dict:
    """Normalize a /api/search/song row, keeping the required public fields."""
    s = dict(song or {})
    name = str(s.get("name") or s.get("title") or "")
    title = str(s.get("title") or name)
    raw_q = s.get("qualities")
    qualities = [dict(q) for q in raw_q if isinstance(q, dict)] if isinstance(raw_q, list) else []
    has_lossless = s.get("has_lossless")
    if has_lossless is None and "has_lossless" not in s and qualities:
        has_lossless = any(str(q.get("format") or "").lower() == "flac" for q in qualities)
    try:
        duration = int(float(s.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    return {
        "rid": str(s.get("rid") or ""),
        "name": name,
        "title": title,
        "artist": str(s.get("artist") or ""),
        "album": str(s.get("album") or ""),
        "duration": duration,
        "cover": str(s.get("cover") or ""),
        "has_lossless": has_lossless if isinstance(has_lossless, bool) else None,
        "qualities": qualities,
    }


def _api_search_songs(keyword: str, limit: int = 10) -> list[dict]:
    size = _clamp_limit(limit, 10)
    data = ac.get("/api/search/song?keyword=" + ac.quote(keyword) + f"&size={size}")
    raw = data.get("songs")
    return [_normalize_song(s) for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []


def _first_song_for_keyword(keyword: str) -> dict:
    songs = _api_search_songs(keyword, 1)
    if not songs:
        raise ToolError(f"没有搜索到歌曲：{keyword}")
    return songs[0]


def _song_job_body(song: dict, args: dict) -> dict:
    """Build a POST /api/job body for a single-song task (kind:"song")."""
    try:
        duration = int(float(song.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    has_lossless = song.get("has_lossless")
    body = {
        "kind": "song",
        "song": {
            "rid": str(song.get("rid") or ""),
            "name": str(song.get("name") or song.get("rid") or ""),
            "artist": str(song.get("artist") or ""),
            "album": str(song.get("album") or ""),
            "duration": duration,
            "has_lossless": has_lossless if isinstance(has_lossless, bool) else None,
        },
        "quality": str(args.get("quality") or "auto"),
        "lyric": bool(args.get("lyric", True)),
        "overwrite": bool(args.get("overwrite", False)),
    }
    out_dir = args.get("out_dir")
    if out_dir:
        body["out_dir"] = str(out_dir)
    return body


def _album_job_body(album: dict, tracks: list[dict], args: dict) -> dict:
    """Build a POST /api/job body for an album task (kind:"album")."""
    clean_tracks = []
    for t in tracks:
        no_raw = t.get("no")
        try:
            no = int(no_raw) if no_raw is not None and str(no_raw).isdigit() else None
        except (TypeError, ValueError):
            no = None
        try:
            duration = int(float(t.get("duration") or 0))
        except (TypeError, ValueError):
            duration = 0
        has_lossless = t.get("has_lossless")
        clean_tracks.append({
            "rid": str(t.get("rid") or ""),
            "name": str(t.get("name") or ""),
            "artist": str(t.get("artist") or ""),
            "duration": duration,
            "has_lossless": has_lossless if isinstance(has_lossless, bool) else None,
            "no": no if no and no > 0 else None,
        })
    body = {
        "kind": "album",
        "album": {
            "albumid": str(album.get("albumid") or ""),
            "name": str(album.get("name") or ""),
            "artist": str(album.get("artist") or ""),
            "cover": str(album.get("cover") or ""),
        },
        "tracks": clean_tracks,
        "quality": str(args.get("quality") or "auto"),
        "lyric": bool(args.get("lyric", True)),
        "overwrite": bool(args.get("overwrite", False)),
    }
    out_dir = args.get("out_dir")
    if out_dir:
        body["out_dir"] = str(out_dir)
    return body


# ---------------------------------------------------------------------------
# Tool schemas
# ---------------------------------------------------------------------------

QUALITY_PROP = {
    "type": "string", "enum": QUALITY_ENUM, "default": "auto",
    "description": "音质：auto=最高音质并自动降级；flac=无损优先（不可用则降级）；mp3_320；mp3_128",
}

PLAYLIST_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "rid": {"type": "string", "description": "歌曲 rid（在线曲目必填；本地曲目可只给 path）"},
        "path": {"type": "string", "description": "可选：本地曲库相对路径（已下载的本地曲目）"},
        "name": {"type": "string", "description": "歌名"},
        "artist": {"type": "string", "description": "歌手"},
        "album": {"type": "string", "description": "专辑名"},
        "duration": {"type": "integer", "description": "时长（秒）"},
        "has_lossless": {"type": ["boolean", "null"], "description": "是否有 FLAC 无损"},
    },
}

TOOLS = [
    {
        "name": "search_album",
        "description": "按关键词搜索专辑（酷我音乐上游）。返回专辑列表：albumid、专辑名、歌手、发行日期、曲目数、公司、封面。"
                       "拿到 albumid 后可调用 get_album 查看曲目，或直接 download_album 下载整张/所选曲目。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "专辑名或歌手名，例如：叶惠美、周杰伦"},
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 30,
                          "description": "返回条数，默认 10"},
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "get_album",
        "description": "获取专辑详情和完整曲目列表（每首含 rid、曲名、歌手、时长、是否有 FLAC 无损）。"
                       "album 可以传专辑 ID、酷我专辑链接（https://www.kuwo.cn/album_detail/1293），或专辑名关键词（取搜索结果第一张）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "album": {"type": "string", "description": "专辑 ID / 酷我专辑链接 / 专辑名关键词"},
            },
            "required": ["album"],
        },
    },
    {
        "name": "download_album",
        "description": "下载专辑（整张或指定曲目，任务类型 album），任务在本地服务后台执行。"
                       "返回 job_id 后请每隔 1-2 秒调用 get_job_status 查询，直到 status 为 completed 或 cancelled；"
                       "或传 wait=true 阻塞等待完成（整张无损专辑可能需要数分钟）。"
                       "已存在的文件默认跳过；输出到 <输出根目录>/<专辑名 - 歌手>/ 下，文件名为「序号 歌名 - 歌手.扩展名」。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "album": {"type": "string", "description": "专辑 ID / 酷我专辑链接 / 专辑名关键词"},
                "tracks": {"type": "array", "items": {"type": "integer"},
                           "description": "可选：只下载这些曲目序号（从 1 开始），如 [1,3,5]；不传=整张专辑"},
                "rids": {"type": "array", "items": {"type": "string"},
                         "description": "可选：按 rid 精确选择曲目（与 tracks 同时传时取交集）"},
                "quality": QUALITY_PROP,
                "lyric": {"type": "boolean", "default": True, "description": "是否同时保存 .lrc 歌词"},
                "overwrite": {"type": "boolean", "default": False, "description": "是否覆盖已存在文件"},
                "out_dir": {"type": "string", "description": "可选：本次输出根目录（覆盖默认下载目录）"},
                "wait": {"type": "boolean", "default": False, "description": "是否阻塞等待任务完成"},
                "timeout": {"type": "number", "default": 900, "description": "wait=true 时的最长等待秒数"},
            },
            "required": ["album"],
        },
    },
    {
        "name": "search_song",
        "description": "按歌名/歌手搜索单曲。返回 songs[]：rid、name、title、artist、album、duration、cover、"
                       "has_lossless、qualities（格式/码率/大小）。拿到 rid 后可调用 download_song(rid=...) 下载。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "歌名 / 歌手 + 歌名"},
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 30},
            },
            "required": ["keyword"],
        },
    },
    {
        "name": "download_song",
        "description": "下载单曲（任务类型 song）。传 keyword 时通过单曲搜索自动取搜索结果第一首；或传 rid（可同时传 name/artist/album 便于命名）。"
                       "支持 wait=true 阻塞等待，或返回 job_id 后轮询 get_job_status。"
                       "输出到 <输出根目录>/<歌名 - 歌手>/ 下，同名 .lrc。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "关键词（取搜索结果第一首）"},
                "rid": {"type": "string", "description": "歌曲 rid（可从 search_song 或 search_lyric 获取）"},
                "name": {"type": "string", "description": "歌名（配合 rid 使用，用于文件命名）"},
                "artist": {"type": "string", "description": "歌手（配合 rid 使用）"},
                "album": {"type": "string", "description": "专辑名（可选，配合 rid 使用）"},
                "quality": QUALITY_PROP,
                "lyric": {"type": "boolean", "default": True},
                "overwrite": {"type": "boolean", "default": False},
                "out_dir": {"type": "string", "description": "可选：本次输出根目录"},
                "wait": {"type": "boolean", "default": False},
                "timeout": {"type": "number", "default": 900},
            },
        },
    },
    {
        "name": "get_job_status",
        "description": "查询下载任务的状态与逐曲目进度，适用于专辑（album）、单曲（song）和多曲合集（songs）三类任务。"
                       "返回 job.kind / job.title 以及 status（queued/running/completed/cancelled）；"
                       "items[].status: pending/resolving/downloading/done/skipped/failed/cancelled。"
                       "不传 job_id 时返回最近的任务列表。",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string", "description": "download_album / download_song 返回的任务 ID"}},
        },
    },
    {
        "name": "cancel_job",
        "description": "取消正在进行的下载任务（专辑/单曲/多曲合集通用；当前曲目会中止，剩余曲目标记为 cancelled）。",
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    },
    {
        "name": "get_config",
        "description": "读取下载器配置：默认下载根目录、本地服务地址、当前是否有任务在运行（含活动任务的 kind/title）。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "set_out_dir",
        "description": "修改默认下载根目录（会创建目录并验证可写）。之后的下载任务若不传 out_dir 就保存到这里。",
        "inputSchema": {
            "type": "object",
            "properties": {"out_dir": {"type": "string", "description": "新的下载根目录绝对路径，例如 E:\\Music\\InfinityMusicDownloader"}},
            "required": ["out_dir"],
        },
    },
    {
        "name": "search_lyric",
        "description": "按歌词片段或关键词搜索歌名（按歌词搜歌）。q 支持纯歌词片段、歌词 + 歌名/歌手提示、带引号句子。"
                       "返回 songs[]：rid、name、artist、album、lyric_snippet（命中歌词片段）、"
                       "matched_line（命中的原始歌词行）、score（0-100 匹配度，按降序）以及 "
                       "title/duration/cover/has_lossless/qualities。"
                       "拿到 rid 后可直接调用 download_song(rid=..., name=..., artist=...) 下载。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "歌词片段或关键词，例如：从前从前有个人爱你很久"},
                "limit": {"type": "integer", "default": 10, "minimum": 1, "maximum": 30,
                          "description": "返回条数，默认 10"},
            },
            "required": ["q"],
        },
    },
    {
        "name": "list_playlists",
        "description": "列出全部播放列表摘要。播放列表 = 用户自定义歌单，混合已下载/待下载的曲目。"
                       "返回 count 与 playlists[]（每列表含 id、name、count、downloaded、pending、downloading、missing "
                       "及 created_at、updated_at、sort）。拿到 id 后可调用 get_playlist 查看条目。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_playlist",
        "description": "查看播放列表详情：传 id 直取；只传 name 时按名称精确匹配（0 个或多个同名会返回 ok:false 并在 error 里列出候选 id/name/count，请据此追问用户）。"
                       "播放列表 = 用户自定义歌单，混合已下载/待下载的曲目。"
                       "返回 id、各状态计数（downloaded/pending/downloading/missing）与前 30 条条目（key、rid、name、artist、state）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "播放列表 id（如 pl_a1b2c3d4）"},
                "name": {"type": "string", "description": "播放列表名称（精确匹配；不知道 id 时才用）"},
            },
        },
    },
    {
        "name": "create_playlist",
        "description": "创建播放列表（用户自定义歌单，可混合已下载/待下载的曲目），可同时用 items 一次加入多首（与 /api/playlists + /api/playlist/add 同一套校验）。"
                       "返回新列表的 id 与摘要；创建播放列表不会改动本地音频文件。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "列表名称（strip 后 1-40 字）"},
                "items": {"type": "array", "items": PLAYLIST_ITEM_SCHEMA,
                          "description": "可选：创建时同时加入的曲目"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "add_to_playlist",
        "description": "往播放列表添加曲目（1-50 条；按 key 去重，重复条目在 skipped 里返回）。"
                       "playlist_id 优先；只给 name 时按名称唯一匹配，找不到或有多个同名会返回 ok:false（请让用户指定 id）。"
                       "播放列表 = 用户自定义歌单，混合已下载/待下载的曲目。返回 added / skipped 与列表摘要。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "playlist_id": {"type": "string", "description": "目标播放列表 id（优先）"},
                "name": {"type": "string", "description": "目标播放列表名称（未给 playlist_id 时按名称唯一匹配）"},
                "items": {"type": "array", "minItems": 1, "maxItems": 50, "items": PLAYLIST_ITEM_SCHEMA,
                          "description": "要加入的曲目，1-50 条"},
            },
            "required": ["items"],
        },
    },
    {
        "name": "remove_from_playlist",
        "description": "从播放列表移除条目：keys 可传条目 key 或 rid（先按 key 精确匹配，再按 rid 匹配）；all=true 时清空该列表全部条目（清空不是删列表，列表与名称保留）。"
                       "keys 与 all 至少给一个。只改列表数据，不会删除本地音频文件。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "播放列表 id"},
                "keys": {"type": "array", "items": {"type": "string"},
                         "description": "要移除的条目 key 或 rid 列表"},
                "all": {"type": "boolean", "default": False,
                        "description": "true=清空该列表全部条目（不是删列表）"},
            },
            "required": ["id"],
        },
    },
    {
        "name": "rename_playlist",
        "description": "重命名播放列表（只改名称，不动条目）。播放列表 = 用户自定义歌单，混合已下载/待下载的曲目。"
                       "name：strip 后 1-40 字；允许与其他列表重名（按 id 区分）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "播放列表 id"},
                "name": {"type": "string", "description": "新名称（strip 后 1-40 字）"},
            },
            "required": ["id", "name"],
        },
    },
    {
        "name": "delete_playlist",
        "description": "删除播放列表（只删列表数据，不删除任何本地音频文件）。调用前请先向用户确认要删除的列表（id 与名称）。"
                       "播放列表 = 用户自定义歌单，混合已下载/待下载的曲目；删除列表不会删除本地音频文件。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "播放列表 id"}},
            "required": ["id"],
        },
    },
    {
        "name": "download_playlist",
        "description": "把整个播放列表的待下载曲目建成 1 个下载任务（kind=songs，标题=列表名），先跳过已下载/下载中/文件已移除的条目，无 20 首上限"
                       "（与 download_song/download_album 的 20 首上限不同）。无待下载会报错，已有任务在跑返回 BUSY。"
                       "返回 job_id 后请像 download_album 一样每隔 1-2 秒调用 get_job_status 轮询，直到 status 为 completed 或 cancelled。"
                       "播放列表 = 用户自定义歌单，混合已下载/待下载的曲目。",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "string", "description": "播放列表 id"}},
            "required": ["id"],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------

def _tool_search_album(args: dict) -> dict:
    keyword = str(args.get("keyword") or "").strip()
    if not keyword:
        raise ToolError("keyword 不能为空")
    limit = _clamp_limit(args.get("limit"), 10)
    data = ac.get("/api/album/search?q=" + ac.quote(keyword) + f"&size={limit}")
    return {"ok": True, "keyword": keyword, "albums": data.get("albums", [])}


def _tool_get_album(args: dict) -> dict:
    ref = str(args.get("album") or "").strip()
    if not ref:
        raise ToolError("album 不能为空（专辑 ID、酷我专辑链接或专辑名）")
    data = ac.resolve_album(ref)
    album, tracks = data["album"], data["tracks"]
    return {
        "ok": True,
        "matched_by": data.get("matched_by", "album_ref"),
        "album": album,
        "track_count": len(tracks),
        "tracks": [{"index": i, **t} for i, t in enumerate(tracks, 1)],
    }


def _tool_download_album(args: dict) -> dict:
    ref = str(args.get("album") or "").strip()
    if not ref:
        raise ToolError("album 不能为空（专辑 ID、酷我专辑链接或专辑名）")
    detail = ac.resolve_album(ref)
    album, tracks = detail["album"], detail["tracks"]
    indexes = args.get("tracks")
    rids = args.get("rids")
    if indexes is not None and not isinstance(indexes, list):
        raise ToolError("tracks 必须是曲目序号的数组，例如 [1,3,5]")
    if rids is not None and not isinstance(rids, list):
        raise ToolError("rids 必须是 rid 字符串数组")
    try:
        selected = ac.select_tracks(tracks,
                                    [int(i) for i in indexes] if indexes else None,
                                    [str(r) for r in rids] if rids else None)
    except ValueError as e:
        raise ToolError(f"tracks 必须是曲目序号的数组，例如 [1,3,5]：{e}")
    body = _album_job_body(album, selected, args)
    job = ac.start_job(body)
    result = {"ok": True, "job_id": job["id"], "status": job["status"],
              "kind": _job_kind(job), "title": _job_title(job),
              "album": {"albumid": album.get("albumid"), "name": album.get("name"), "artist": album.get("artist")},
              "total": job["total"], "out_dir": job["out_dir"],
              "tracks": [{"index": it["index"], "rid": it["rid"], "title": it["title"]} for it in job["items"]]}
    if args.get("wait"):
        timeout = float(args.get("timeout") or 900)
        snap = ac.wait_job(job["id"], timeout=timeout, interval=1.0)
        result["job"] = _compact_job(snap)
        result["status"] = snap["status"]
        result["message"] = ("任务完成" if snap["status"] == "completed"
                             else "任务被取消" if snap["status"] == "cancelled"
                             else "等待超时，任务仍在后台运行，可继续调用 get_job_status")
    else:
        result["message"] = ("任务已创建，请每隔 1-2 秒调用 get_job_status(job_id) 直到 status 为 completed；"
                             "若返回 BUSY，说明有任务在运行，先等待其完成。")
    return result


def _tool_search_song(args: dict) -> dict:
    keyword = str(args.get("keyword") or "").strip()
    if not keyword:
        raise ToolError("keyword 不能为空")
    limit = _clamp_limit(args.get("limit"), 10)
    songs = _api_search_songs(keyword, limit)
    return {"ok": True, "keyword": keyword, "count": len(songs), "songs": songs}


def _tool_download_song(args: dict) -> dict:
    keyword = str(args.get("keyword") or "").strip()
    rid = str(args.get("rid") or "").strip()
    name = str(args.get("name") or "").strip()
    artist = str(args.get("artist") or "").strip()
    if rid:
        song = {"rid": rid, "name": name or rid, "artist": artist,
                "album": str(args.get("album") or ""), "duration": 0, "has_lossless": None}
    elif keyword:
        song = _first_song_for_keyword(keyword)
    else:
        raise ToolError("需要提供 keyword 或 rid")
    body = _song_job_body(song, args)
    job = ac.start_job(body)
    result = {"ok": True, "job_id": job["id"], "status": job["status"],
              "kind": _job_kind(job), "title": _job_title(job),
              "total": job.get("total") or 1,
              "track": {"rid": song["rid"], "title": song["name"], "artist": song.get("artist", "")},
              "out_dir": job["out_dir"]}
    if args.get("wait"):
        timeout = float(args.get("timeout") or 900)
        snap = ac.wait_job(job["id"], timeout=timeout, interval=1.0)
        result["job"] = _compact_job(snap)
        result["status"] = snap["status"]
        result["message"] = ("任务完成" if snap["status"] == "completed"
                             else "任务被取消" if snap["status"] == "cancelled"
                             else "等待超时，任务仍在后台运行")
    else:
        result["message"] = "任务已创建，请调用 get_job_status(job_id) 查询进度"
    return result


def _tool_search_lyric(args: dict) -> dict:
    q = str(args.get("q") or "").strip()
    if not q:
        raise ToolError("请输入歌词片段或关键词")
    limit = _clamp_limit(args.get("limit"), 10)
    data = ac.get("/api/search/lyric?q=" + ac.quote(q) + f"&limit={limit}")
    songs = data.get("songs")
    songs = songs if isinstance(songs, list) else []
    try:
        count = int(data.get("count")) if data.get("count") is not None else len(songs)
    except (TypeError, ValueError):
        count = len(songs)
    try:
        got_limit = int(data.get("limit")) if data.get("limit") is not None else limit
    except (TypeError, ValueError):
        got_limit = limit
    out = {
        "ok": True,
        "query": data.get("query") or q,
        "limit": got_limit,
        "count": count,
        "songs": songs,
    }
    if data.get("message"):
        out["message"] = data.get("message")
    return out


def _playlist_candidates(rows: list[dict]) -> list[dict]:
    """Compact {id,name,count} rows for a name-lookup ambiguity message."""
    return [{"id": r.get("id"), "name": r.get("name"), "count": r.get("count")} for r in rows]


def _playlist_candidates_text(rows: list[dict]) -> str:
    return "；".join(f"{r.get('id')} {r.get('name')}（{r.get('count')} 首）" for r in rows) or "（无）"


def _resolve_playlist_by_name(name: str) -> tuple[str | None, dict | None]:
    """Resolve a playlist name to its id. Returns (id, None) or (None, error-result)."""
    data = ac.get("/api/playlists")
    rows = data.get("playlists") if isinstance(data.get("playlists"), list) else []
    exact = [p for p in rows if str(p.get("name") or "") == name]
    if len(exact) == 1:
        return str(exact[0].get("id")), None
    if len(exact) > 1:
        return None, {
            "ok": False,
            "error": f"存在 {len(exact)} 个同名播放列表「{name}」，请按 id 指定：{_playlist_candidates_text(exact)}",
            "candidates": _playlist_candidates(exact),
        }
    return None, {
        "ok": False,
        "error": f"没有找到名为「{name}」的播放列表。现有播放列表：{_playlist_candidates_text(rows)}",
        "candidates": _playlist_candidates(rows),
    }


def _clean_playlist_item(raw) -> dict:
    """Keep only the supported item fields, dropping None/empty placeholders."""
    if not isinstance(raw, dict):
        raise ToolError("items 里的每一项必须是对象")
    out = {}
    for key in ("rid", "path", "name", "artist", "album", "duration", "has_lossless", "source"):
        val = raw.get(key)
        if val is not None and val != "":
            out[key] = val
    return out


def _tool_list_playlists(args: dict) -> dict:
    data = ac.get("/api/playlists")
    playlists = data.get("playlists") if isinstance(data.get("playlists"), list) else []
    return {"ok": True, "count": data.get("count", len(playlists)), "playlists": playlists}


def _tool_get_playlist(args: dict) -> dict:
    pid = str(args.get("id") or "").strip()
    name = str(args.get("name") or "").strip()
    if not pid and not name:
        raise ToolError("需要提供 id 或 name")
    if not pid:
        pid, err = _resolve_playlist_by_name(name)
        if err:
            return err
    data = ac.get("/api/playlist?id=" + ac.quote(pid))
    pl = data.get("playlist") or {}
    items = pl.get("items") if isinstance(pl.get("items"), list) else []
    short = [{
        "key": it.get("key"), "rid": it.get("rid"), "name": it.get("name"),
        "artist": it.get("artist"), "state": it.get("state"),
    } for it in items[:30]]
    out = {
        "ok": True,
        "id": pl.get("id"), "name": pl.get("name"),
        "count": pl.get("count"), "downloaded": pl.get("downloaded"),
        "pending": pl.get("pending"), "downloading": pl.get("downloading"),
        "missing": pl.get("missing"), "sort": pl.get("sort"),
        "items": short,
        "items_total": pl.get("count", len(items)),
    }
    if len(items) > 30:
        out["truncated"] = True
        out["message"] = f"仅显示前 30 条，共 {len(items)} 条；用 list_playlists 可看计数摘要。"
    return out


def _tool_create_playlist(args: dict) -> dict:
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("name 不能为空")
    raw_items = args.get("items")
    if raw_items is not None and not isinstance(raw_items, list):
        raise ToolError("items 必须是数组")
    res = ac.post("/api/playlists", {"name": name})
    pl = res.get("playlist") or {}
    out = {"ok": True, "id": pl.get("id"), "playlist": pl}
    if raw_items:
        try:
            add = ac.post("/api/playlist/add", {"id": pl.get("id"), "items": [_clean_playlist_item(it) for it in raw_items]})
        except ac.ServiceError as e:
            return {"ok": False, "id": pl.get("id"), "playlist": pl, "created": True,
                    "error": f"播放列表已创建（id={pl.get('id')}），但 items 添加失败：{e}",
                    "code": e.code}
        out["added"] = add.get("added", 0)
        out["skipped"] = add.get("skipped") or []
        if isinstance(add.get("playlist"), dict):
            out["playlist"] = add["playlist"]
    out["message"] = f"已创建播放列表「{name}」（id={pl.get('id')}）"
    return out


def _tool_add_to_playlist(args: dict) -> dict:
    pid = str(args.get("playlist_id") or "").strip()
    name = str(args.get("name") or "").strip()
    raw_items = args.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise ToolError("items 必须是非空数组（1-50 条）")
    if len(raw_items) > 50:
        raise ToolError("items 一次最多 50 条")
    if not pid:
        if not name:
            raise ToolError("需要提供 playlist_id 或 name")
        pid, err = _resolve_playlist_by_name(name)
        if err:
            return err
    res = ac.post("/api/playlist/add", {"id": pid, "items": [_clean_playlist_item(it) for it in raw_items]})
    pl = res.get("playlist") or {}
    return {"ok": True, "playlist_id": pid, "name": pl.get("name"), "count": pl.get("count"),
            "added": res.get("added", 0), "skipped": res.get("skipped") or [],
            "playlist": res.get("playlist")}


def _tool_remove_from_playlist(args: dict) -> dict:
    pid = str(args.get("id") or "").strip()
    if not pid:
        raise ToolError("id 不能为空")
    if args.get("all"):
        res = ac.post("/api/playlist/clear", {"id": pid})
        return {"ok": True, "action": "clear_playlist", "id": pid,
                "removed": res.get("removed", 0), "count": 0,
                "message": "已清空播放列表的全部条目（列表与名称保留，未删除任何本地音频文件）"}
    keys = args.get("keys")
    if keys is None:
        raise ToolError("需要提供 keys，或传 all:true 清空列表")
    if not isinstance(keys, list) or not keys:
        raise ToolError("keys 必须是非空字符串数组")
    # 先按 key 精确匹配，再按 rid 匹配（key 规则：有 rid 时 key 就是 rid）。
    detail = ac.get("/api/playlist?id=" + ac.quote(pid)).get("playlist") or {}
    items = detail.get("items") or []
    by_key = {str(it.get("key")) for it in items if it.get("key") is not None}
    by_rid: dict[str, list[str]] = {}
    for it in items:
        rid = str(it.get("rid") or "")
        if rid and it.get("key") is not None:
            by_rid.setdefault(rid, []).append(str(it.get("key")))
    send_keys: list[str] = []
    for raw in keys:
        token = str(raw).strip()
        if not token:
            continue
        if token in by_key:
            resolved = [token]
        elif token in by_rid:
            resolved = by_rid[token]
        else:
            resolved = [token]  # 交给服务端按「不存在的 key 忽略」处理
        for k in resolved:
            if k not in send_keys:
                send_keys.append(k)
    res = ac.post("/api/playlist/remove", {"id": pid, "keys": send_keys})
    return {"ok": True, "action": "remove_from_playlist", "id": pid,
            "removed": res.get("removed", 0), "count": res.get("count")}


def _tool_rename_playlist(args: dict) -> dict:
    pid = str(args.get("id") or "").strip()
    name = str(args.get("name") or "").strip()
    if not pid:
        raise ToolError("id 不能为空")
    if not name:
        raise ToolError("name 不能为空")
    res = ac.post("/api/playlist/rename", {"id": pid, "name": name})
    return {"ok": True, "id": pid, "playlist": res.get("playlist")}


def _tool_delete_playlist(args: dict) -> dict:
    pid = str(args.get("id") or "").strip()
    if not pid:
        raise ToolError("id 不能为空")
    ac.post("/api/playlist/delete", {"id": pid})
    return {"ok": True, "id": pid, "deleted": True,
            "message": "播放列表已删除（只删列表数据，未删除任何本地音频文件）"}


def _tool_download_playlist(args: dict) -> dict:
    pid = str(args.get("id") or "").strip()
    if not pid:
        raise ToolError("id 不能为空")
    res = ac.post("/api/playlist/download", {"id": pid})
    job = res.get("job") or {}
    queued = res.get("queued")
    return {
        "ok": True, "job_id": job.get("id"), "status": job.get("status"),
        "kind": job.get("kind") or "songs", "title": job.get("title"),
        "total": job.get("total"), "queued": queued if queued is not None else job.get("total"),
        "skipped": res.get("skipped") or {},
        "message": "播放列表下载任务已创建（整列表 1 个 kind=songs 任务，已跳过已下载/下载中条目）；"
                   "请每隔 1-2 秒调用 get_job_status(job_id) 直到 status 为 completed 或 cancelled。",
    }


def _compact_job(snap: dict) -> dict:
    """Job snapshot kept small enough for an LLM context, with all useful fields."""
    c = snap.get("counts") or {}
    return {
        "id": snap["id"], "kind": _job_kind(snap), "title": _job_title(snap),
        "status": snap["status"], "progress": snap.get("progress", 0),
        "counts": {k: v for k, v in c.items() if v},
        "out_dir": snap.get("out_dir"), "quality": snap.get("quality"),
        "current": snap.get("current"),
        "items": [{
            "index": it["index"], "rid": it["rid"], "title": it["title"],
            "status": it["status"], "percent": it.get("percent", 0),
            "format": it.get("format") or None, "bitrate": it.get("bitrate") or None,
            "total": it.get("total") or None, "path": it.get("path") or None,
            "lyric_path": it.get("lyric_path") or None,
            "note": it.get("note") or None, "error": it.get("error") or None,
        } for it in snap.get("items", [])],
    }


def _tool_get_job_status(args: dict) -> dict:
    job_id = str(args.get("job_id") or "").strip()
    if job_id:
        data = ac.get("/api/job?id=" + ac.quote(job_id))
        return {"ok": True, "job": _compact_job(data["job"])}
    jobs = ac.get("/api/jobs").get("jobs") or []
    return {"ok": True, "jobs": [{
        "id": j["id"], "kind": _job_kind(j), "title": _job_title(j),
        "status": j["status"], "progress": j.get("progress", 0),
        "album": j.get("album"), "total": j.get("total"),
        "counts": {k: v for k, v in (j.get("counts") or {}).items() if v},
        "out_dir": j.get("out_dir"), "created": j.get("created"),
    } for j in jobs]}


def _tool_cancel_job(args: dict) -> dict:
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        raise ToolError("job_id 不能为空")
    res = ac.post("/api/job/cancel", {"id": job_id})
    return {"ok": True, "job": _compact_job(res["job"])}


def _tool_get_config(args: dict) -> dict:
    cfg = ac.get("/api/config")["config"]
    active = None
    try:
        jobs = ac.get("/api/jobs").get("jobs") or []
        running = [j for j in jobs if j.get("status") in ("queued", "running")]
        if running:
            j = running[0]
            active = {"id": j["id"], "kind": _job_kind(j), "title": _job_title(j),
                      "album": j.get("album"), "progress": j.get("progress"),
                      "total": j.get("total")}
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "config": {"out_dir": cfg.get("out_dir"), "port": cfg.get("port")},
            "base_url": ac.ensure_server(), "active_job": active,
            "cli_entry": str(APP_DIR / "kwdl.py")}


def _tool_set_out_dir(args: dict) -> dict:
    out_dir = str(args.get("out_dir") or "").strip()
    if not out_dir:
        raise ToolError("out_dir 不能为空")
    res = ac.post("/api/config", {"out_dir": out_dir})
    return {"ok": True, "config": res["config"], "message": "默认下载目录已更新"}


HANDLERS = {
    "search_album": _tool_search_album,
    "get_album": _tool_get_album,
    "download_album": _tool_download_album,
    "search_song": _tool_search_song,
    "download_song": _tool_download_song,
    "get_job_status": _tool_get_job_status,
    "cancel_job": _tool_cancel_job,
    "get_config": _tool_get_config,
    "set_out_dir": _tool_set_out_dir,
    "search_lyric": _tool_search_lyric,
    "list_playlists": _tool_list_playlists,
    "get_playlist": _tool_get_playlist,
    "create_playlist": _tool_create_playlist,
    "add_to_playlist": _tool_add_to_playlist,
    "remove_from_playlist": _tool_remove_from_playlist,
    "rename_playlist": _tool_rename_playlist,
    "delete_playlist": _tool_delete_playlist,
    "download_playlist": _tool_download_playlist,
}


# ---------------------------------------------------------------------------
# JSON-RPC loop
# ---------------------------------------------------------------------------

def _log(msg: str) -> None:
    try:
        logging.info(msg)
    except Exception:  # noqa: BLE001
        pass


INSTRUCTIONS = (
    "Infinity Music Downloader（无限音乐下载器）是通用音乐下载器，支持五类能力："
    "① 音乐搜索与下载：search_song 按歌名/歌手搜单曲 → download_song(rid=...) 创建单曲任务（也可直接传 keyword）；"
    "② 专辑搜索与下载：search_album 找专辑 → get_album 看曲目 → download_album 下载整张或所选曲目；"
    "③ 按歌词搜歌名：search_lyric 输入歌词片段或关键词，返回命中歌曲、命中歌词行与匹配度 → download_song(rid=...) 下载；"
    "④ 下载管理与配置：get_job_status 查询任务进度（不传 job_id 返回最近任务）、cancel_job 取消任务、"
    "get_config / set_out_dir 查看或修改下载目录。"
    "⑤ 播放列表：list_playlists / get_playlist / create_playlist / add_to_playlist / remove_from_playlist / "
    "rename_playlist / delete_playlist / download_playlist——播放列表 = 用户自定义歌单，混合已下载/待下载曲目；"
    "删除列表/移除条目不会删除本地音频文件；download_playlist 把整列表建成 1 个下载任务（先跳过已下载），"
    "返回 job_id 后像 download_album 一样轮询 get_job_status。"
    "任务在本地服务后台执行：创建任务返回 job_id 后，每 1-2 秒调用 get_job_status 轮询直到 status 为 completed 或 cancelled；"
    "也可传 wait=true 一次等完。若返回 BUSY，说明已有任务在运行，先等待其完成或取消。"
)


def handle_request(method: str, params: dict) -> dict:
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": APP_NAME, "title": APP_TITLE, "version": APP_VERSION},
            "instructions": INSTRUCTIONS,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in HANDLERS:
            return {"content": [{"type": "text", "text": f"未知工具: {name}"}], "isError": True}
        try:
            result = HANDLERS[name](args if isinstance(args, dict) else {})
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": bool(result.get("ok") is False)}
        except (ToolError, ac.ServiceError) as e:
            code = getattr(e, "code", None)
            payload = {"ok": False, "error": str(e)}
            if code:
                payload["code"] = code
            return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                    "isError": True}
        except Exception as e:  # noqa: BLE001
            _log("tool %s failed: %s\n%s" % (name, e, traceback.format_exc()))
            return {"content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"内部错误: {e}"}, ensure_ascii=False)}],
                    "isError": True}
    if method == "resources/list":
        return {"resources": []}
    if method == "prompts/list":
        return {"prompts": []}
    raise RpcError(-32601, f"Method not found: {method}")


def _write(obj: dict) -> None:
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def main() -> int:
    _log("mcp server started, python=%s" % sys.executable)
    for raw in sys.stdin.buffer:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw.decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(msg, dict):
            continue
        method = msg.get("method")
        mid = msg.get("id")
        if method is None:
            continue
        if mid is None:
            # notification (e.g. notifications/initialized) -> no response
            continue
        try:
            result = handle_request(method, msg.get("params") or {})
            _write({"jsonrpc": "2.0", "id": mid, "result": result})
        except RpcError as e:
            _write({"jsonrpc": "2.0", "id": mid, "error": {"code": e.code, "message": str(e)}})
        except Exception as e:  # noqa: BLE001
            _log("rpc %s failed: %s\n%s" % (method, e, traceback.format_exc()))
            _write({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
