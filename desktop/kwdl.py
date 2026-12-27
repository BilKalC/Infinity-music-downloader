#!/usr/bin/env python3
"""kwdl.py — Infinity Music Downloader（无限音乐下载器）· 命令行 / Agent 入口

作为「服务端」的轻量客户端：若本地服务未运行会自动在后台拉起，
因此 CLI 创建的任务在网页界面里同样能看到进度。

四类能力：音乐搜索与下载 / 专辑搜索与下载 / 按歌词搜歌名 / 下载管理与配置。

常用：
  python kwdl.py song-search "周杰伦 晴天" --json
  python kwdl.py song-download 228908 --quality flac --wait
  python kwdl.py song-download "周杰伦 晴天" --wait
  python kwdl.py lyric-search "从前从前有个人爱你很久" --json
  python kwdl.py album-search "叶惠美" --json
  python kwdl.py album 1293 --json
  python kwdl.py album-download 1293 --quality auto --lyric --wait --json
  python kwdl.py album-download "https://www.kuwo.cn/album_detail/1293" --quality mp3_320 --wait
  python kwdl.py search "周杰伦 晴天" --json          # song-search 的兼容别名
  python kwdl.py job <job_id> [--watch] [--json]
  python kwdl.py jobs [--json]
  python kwdl.py cancel <job_id>
  python kwdl.py config [--out DIR] [--json]
  python kwdl.py guide [--json]
  python kwdl.py serve [--open]
  python kwdl.py playlists --json                     # 播放列表摘要
  python kwdl.py playlist-create "深夜" --json        # 新建播放列表
  python kwdl.py playlist-add <id> 228908 238210 --json
  python kwdl.py playlist-download <id> --wait --json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import agent_client as ac  # noqa: E402

APP_TITLE = "Infinity Music Downloader（无限音乐下载器）"
QUALITIES = ["auto", "flac", "mp3_320", "mp3_128"]
JOB_KINDS = ("album", "song", "songs")
KIND_LABELS = {"album": "专辑", "song": "单曲", "songs": "多曲合集"}
FINAL = ("completed", "cancelled")


def out_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def fmt_dur(sec) -> str:
    sec = max(0, int(sec or 0))
    return f"{sec // 60}:{sec % 60:02d}"


def fmt_size(n) -> str:
    n = float(n or 0)
    if n >= 1048576:
        return f"{n / 1048576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n:.0f} B"


def _clamp_limit(value, default: int = 10) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(1, min(30, n))


def _job_kind(job: dict) -> str:
    kind = job.get("kind")
    return kind if kind in JOB_KINDS else "album"


def _job_title(job: dict) -> str:
    """Display title: prefer job.title (new backend), fall back to album.name for old snapshots."""
    title = str(job.get("title") or "").strip()
    if title:
        return title
    album = job.get("album") or {}
    name = str(album.get("name") or "").strip()
    artist = str(album.get("artist") or "").strip()
    if name and artist:
        return f"{name} - {artist}"
    return name or artist or str(job.get("id") or "")


def _kind_label(job: dict) -> str:
    kind = _job_kind(job)
    return KIND_LABELS.get(kind, kind)


def _normalize_song(song: dict) -> dict:
    """Normalize a /api/search/song row to the public song fields."""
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


def _quality_badge(song: dict) -> str:
    """Human-readable quality marks for non-JSON output."""
    parts = []
    for q in song.get("qualities") or []:
        if not isinstance(q, dict):
            continue
        fmt = str(q.get("format") or "").lower()
        level = str(q.get("level") or "").lower()
        bit = q.get("bitrate")
        if fmt == "flac" or level == "flac":
            label = "FLAC无损"
        elif fmt:
            label = fmt.upper()
        else:
            continue
        if bit:
            label += f" {bit}K"
        if label not in parts:
            parts.append(label)
    if parts:
        return " / ".join(parts)
    hl = song.get("has_lossless")
    if hl is True:
        return "无损"
    if hl is False:
        return "标准音质"
    return "音质未知"


def print_job_progress(snap: dict, use_cr: bool = True) -> None:
    c = snap.get("counts") or {}
    done = c.get("done", 0) + c.get("skipped", 0) + c.get("failed", 0) + c.get("cancelled", 0)
    cur = snap.get("current")
    line = f"  [{done}/{snap.get('total', 0)}] {snap.get('progress', 0):5.1f}%"
    if cur:
        line += f"  {cur.get('status')} #{cur.get('index'):02d} {cur.get('title', '')[:24]} " \
                f"({cur.get('percent', 0):.0f}%)"
    if use_cr:
        print("\r" + line.ljust(78), end="", flush=True)
    else:
        print(line, flush=True)


def print_job_summary(snap: dict) -> None:
    c = snap.get("counts") or {}
    status = snap.get("status")
    print(f"任务 {snap['id']}：{_job_title(snap)}  [{_kind_label(snap)} / {status}]")
    print(f"进度：{c.get('done', 0)} 完成 / {c.get('skipped', 0)} 跳过 / "
          f"{c.get('failed', 0)} 失败 / {c.get('cancelled', 0)} 取消")
    print("目录：", snap.get("out_dir", ""))
    for it in snap.get("items", []):
        st = it.get("status")
        if st == "done":
            print(f"  ✔ {it['index']:02d} {it['title']}  [{str(it.get('format', '')).upper()} "
                  f"{it.get('bitrate') or ''}K, {fmt_size(it.get('total') or it.get('bytes'))}]"
                  + (f"  ({it['note']})" if it.get("note") else ""))
        elif st == "skipped":
            print(f"  = {it['index']:02d} {it['title']}  已存在，跳过")
        elif st == "failed":
            print(f"  ✘ {it['index']:02d} {it['title']}  {it.get('error')}")
        elif st == "cancelled":
            print(f"  - {it['index']:02d} {it['title']}  已取消")


def tick_printer(json_mode: bool, use_cr: bool):
    last = {"t": 0.0}

    def _tick(snap):
        if json_mode:
            return
        now = time.time()
        if snap["status"] in ("queued", "running") and now - last["t"] >= 0.5:
            last["t"] = now
            print_job_progress(snap, use_cr)
    return _tick


def finish_wait(snap: dict, json_mode: bool) -> int:
    if not json_mode:
        if snap["status"] in ("queued", "running"):
            print()
            out_json({"ok": True, "job": snap})
            return 0
        print("\r" + " " * 78 + "\r", end="")
        print_job_summary(snap)
    else:
        out_json({"ok": True, "job": snap})
    failed = (snap.get("counts") or {}).get("failed", 0)
    return 0 if failed == 0 and snap["status"] == "completed" else 2


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_album_search(args) -> int:
    data = ac.get("/api/album/search?q=" + ac.quote(args.keyword) + f"&size={args.limit}")
    if args.json:
        out_json({"ok": True, "albums": data.get("albums", [])})
        return 0
    albums = data.get("albums") or []
    if not albums:
        print("没有找到相关专辑")
        return 1
    for i, a in enumerate(albums, 1):
        print(f"[{i:>2}] albumid={a['albumid']:<10} {a['name']} - {a['artist']}  "
              f"({a.get('pub') or '—'}, {a.get('track_count', '?')} 首, {a.get('company') or '—'})")
    return 0


def cmd_album(args) -> int:
    data = ac.resolve_album(args.ref)
    album, tracks = data["album"], data["tracks"]
    if args.json:
        out_json({"ok": True, "album": album, "tracks": tracks})
        return 0
    print(f"{album.get('name')} - {album.get('artist')}  [{album.get('albumid')}]")
    print(f"发行: {album.get('pub') or '—'} · 曲目: {len(tracks)} · 语言: {album.get('lang') or '—'}")
    for i, t in enumerate(tracks, 1):
        hq = " [无损]" if t.get("has_lossless") else ""
        print(f"  {i:02d}. {t['name']}{hq} - {t['artist']}  ({fmt_dur(t.get('duration'))})  rid={t['rid']}")
    return 0


def _parse_int_list(s: str | None) -> list[int] | None:
    if not s:
        return None
    out = []
    for part in s.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def _parse_rid_list(s: str | None) -> list[str] | None:
    if not s:
        return None
    return [p.strip() for p in s.replace("，", ",").split(",") if p.strip()]


def _run_job_common(res: dict, args) -> int:
    job = res["job"]
    if args.json and not args.wait:
        out_json({"ok": True, "job": job,
                  "message": "任务已创建；可用 `kwdl.py job <id> --watch --json` 或 --wait 等待完成"})
        return 0
    if not args.json:
        print(f"任务 {job['id']} 已创建（{_kind_label(job)}）：{_job_title(job)}  "
              f"({job.get('total', 0)} 首, 音质 {job.get('quality', 'auto')})")
        print(f"输出目录：{job.get('out_dir', '')}")
    if not args.wait:
        return 0
    snap = ac.wait_job(job["id"], timeout=args.timeout, interval=1.0,
                       on_tick=tick_printer(args.json, True))
    return finish_wait(snap, args.json)


def _album_job_body(album: dict, tracks: list[dict], args) -> dict:
    """POST /api/job body for an album task (kind:"album")."""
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
        "album": {"albumid": str(album.get("albumid") or ""), "name": str(album.get("name") or ""),
                  "artist": str(album.get("artist") or ""), "cover": str(album.get("cover") or "")},
        "tracks": clean_tracks,
        "quality": args.quality,
        "lyric": bool(args.lyric),
        "overwrite": bool(args.overwrite),
    }
    if getattr(args, "out", None):
        body["out_dir"] = args.out
    return body


def _song_job_body(song: dict, args) -> dict:
    """POST /api/job body for a single-song task (kind:"song")."""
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
        "quality": args.quality,
        "lyric": bool(args.lyric),
        "overwrite": bool(args.overwrite),
    }
    if getattr(args, "out", None):
        body["out_dir"] = args.out
    return body


def cmd_album_download(args) -> int:
    detail = ac.resolve_album(args.ref)
    album, tracks = detail["album"], detail["tracks"]
    selected = ac.select_tracks(tracks, _parse_int_list(args.tracks), _parse_rid_list(args.rids))
    body = _album_job_body(album, selected, args)
    try:
        res = ac.post("/api/job", body)
    except ac.ServiceError as e:
        if args.json:
            out_json({"ok": False, "error": str(e), "code": e.code})
            return 2
        raise
    return _run_job_common(res, args)


def _song_from_keyword(keyword: str, limit: int = 5) -> dict:
    songs = _api_search_songs(keyword, limit)
    if not songs:
        raise ac.ServiceError(f"没有搜索到歌曲：{keyword}")
    s = songs[0]
    return {"rid": s["rid"], "name": s["name"], "artist": s["artist"], "album": s["album"],
            "duration": s["duration"], "has_lossless": s["has_lossless"]}


def cmd_song_search(args) -> int:
    keyword = str(args.keyword or "").strip()
    if not keyword:
        if args.json:
            out_json({"ok": False, "error": "keyword 不能为空"})
        else:
            print("ERROR: keyword 不能为空", file=sys.stderr)
        return 2
    limit = _clamp_limit(args.limit, 10)
    songs = _api_search_songs(keyword, limit)
    if args.json:
        out_json({"ok": True, "keyword": keyword, "count": len(songs), "songs": songs})
        return 0
    if not songs:
        print("没有搜索到歌曲")
        return 1
    for i, s in enumerate(songs, 1):
        print(f"[{i:>2}] rid={s['rid']:<10} {s['name']} - {s['artist']}  "
              f"({s['album'] or '—'}, {fmt_dur(s['duration'])})  [{_quality_badge(s)}]")
    return 0


# 旧函数名 / 旧子命令 `search` 的兼容别名
cmd_search = cmd_song_search


def cmd_lyric_search(args) -> int:
    q = str(args.query or "").strip()
    if not q:
        if args.json:
            out_json({"ok": False, "error": "请输入歌词片段或关键词"})
        else:
            print("ERROR: 请输入歌词片段或关键词", file=sys.stderr)
        return 2
    limit = _clamp_limit(args.limit, 10)
    data = ac.get("/api/search/lyric?q=" + ac.quote(q) + f"&limit={limit}")
    songs = data.get("songs")
    songs = songs if isinstance(songs, list) else []
    if args.json:
        try:
            count = int(data.get("count")) if data.get("count") is not None else len(songs)
        except (TypeError, ValueError):
            count = len(songs)
        payload = {"ok": True, "query": data.get("query") or q,
                   "limit": data.get("limit") or limit, "count": count, "songs": songs}
        if data.get("message"):
            payload["message"] = data.get("message")
        out_json(payload)
        return 0
    if not songs:
        print(data.get("message") or f"没有找到匹配的歌词：{q}")
        print("提示：可换更完整的歌词片段，或加上歌名/歌手关键词。")
        return 1
    print(f"歌词搜索：{q}（命中 {len(songs)} 首）")
    for i, s in enumerate(songs, 1):
        name = s.get("name") or s.get("title") or ""
        artist = s.get("artist") or ""
        album = s.get("album") or ""
        score = s.get("score")
        if isinstance(score, (int, float)):
            score_txt = f"{float(score):.1f}"
        else:
            score_txt = "—"
        matched = s.get("matched_line") or ""
        snippet = s.get("lyric_snippet") or ""
        print(f"[{i:>2}] {name} - {artist}  [{album}]  匹配度 {score_txt}  rid={s.get('rid', '')}")
        if matched:
            print(f"     命中歌词：{matched}")
        if snippet and snippet != matched:
            print(f"     歌词片段：{snippet}")
    return 0


def cmd_song_download(args) -> int:
    keyword = str(args.keyword or "").strip()
    rid = str(args.rid or "").strip()
    # 兼容 `song-download "<rid>"` 的位置参数写法：纯数字按 rid 处理（仍保留关键词搜索与 --rid）。
    if keyword and re.fullmatch(r"\d+", keyword):
        rid = rid or keyword
        keyword = ""
    if keyword:
        song = _song_from_keyword(keyword)
    elif rid:
        # rid only: best effort (no metadata lookup); has_lossless unknown -> auto tries flac first
        song = {"rid": rid, "name": args.name or rid, "artist": args.artist or "",
                "album": "", "duration": 0, "has_lossless": None}
    else:
        raise ac.ServiceError("需要提供 --rid 或 --keyword")
    body = _song_job_body(song, args)
    try:
        res = ac.post("/api/job", body)
    except ac.ServiceError as e:
        if args.json:
            out_json({"ok": False, "error": str(e), "code": e.code})
            return 2
        raise
    return _run_job_common(res, args)


def cmd_job(args) -> int:
    if args.watch:
        snap = ac.wait_job(args.id, timeout=args.timeout, interval=1.0,
                           on_tick=tick_printer(args.json, True))
        return finish_wait(snap, args.json)
    snap = ac.get("/api/job?id=" + ac.quote(args.id))["job"]
    if args.json:
        out_json({"ok": True, "job": snap})
    else:
        print_job_summary(snap)
        if snap["status"] in ("queued", "running"):
            print_job_progress(snap, use_cr=False)
    return 0


def cmd_jobs(args) -> int:
    jobs = ac.get("/api/jobs").get("jobs") or []
    if args.json:
        out_json({"ok": True, "jobs": jobs})
        return 0
    if not jobs:
        print("暂无任务")
        return 0
    for j in jobs:
        c = j.get("counts") or {}
        print(f"{j['id']}  {j['status']:<10} [{_kind_label(j)}] {_job_title(j)}  "
              f"{c.get('done', 0)}/{j['total']} 完成"
              f"{', ' + str(c.get('failed')) + ' 失败' if c.get('failed') else ''}  {j['out_dir']}")
    return 0


def cmd_cancel(args) -> int:
    res = ac.post("/api/job/cancel", {"id": args.id})
    if args.json:
        out_json({"ok": True, "job": res["job"]})
    else:
        print("已请求取消任务", args.id)
    return 0


def cmd_config(args) -> int:
    if args.out:
        res = ac.post("/api/config", {"out_dir": args.out})
    else:
        res = ac.get("/api/config")
    if args.json:
        out_json({"ok": True, "config": res["config"]})
    else:
        print("下载目录：", res["config"]["out_dir"])
        print("服务端口：", res["config"].get("port"))
    return 0


def cmd_ping(args) -> int:
    base = ac.ensure_server()
    payload = {"ok": True, "http_base": base}
    try:
        info = ac.get("/api/ping", base=base, timeout=3)
        if info.get("app"):
            payload["app"] = info.get("app")
        if info.get("version"):
            payload["version"] = info.get("version")
    except Exception:  # noqa: BLE001
        pass
    if args.json:
        out_json(payload)
    else:
        extra = f"  ({payload.get('app')} {payload.get('version')})" if payload.get("version") else ""
        print("服务在线：", base + extra)
    return 0


def cmd_set_dir(args) -> int:
    res = ac.post("/api/config", {"out_dir": args.path})
    cfg = res["config"]
    if args.json:
        out_json({"ok": True, "config": cfg})
    else:
        print("下载目录已设为：", cfg["out_dir"])
    return 0


def cmd_guide(args) -> int:
    g = ac.get("/api/agent/guide")["guide"]
    if args.json:
        out_json({"ok": True, "guide": g})
        return 0
    print(f"服务地址: {g['http_base']}")
    print(f"MCP 入口: {g['mcp_entry']}")
    print(f"CLI 入口: {g['cli_entry']}")
    print(f"输出目录: {g['out_dir']}")
    print("\nHTTP 接口:")
    for e in g.get("endpoints", []):
        print(f"  {e['method']:<4} {e['path']}  — {e['desc']}")
    print("\nCLI 示例:")
    for c in g.get("cli_examples", []):
        print("  " + c)
    return 0


def cmd_serve(args) -> int:
    cmd = [ac.python_exe(), str(APP_DIR / "server.py")]
    if args.desktop:
        cmd.append("--desktop")
    if args.open:
        cmd.append("--open")
    return subprocess.call(cmd, cwd=str(APP_DIR))


# ---------------------------------------------------------------------------
# playlist commands (1.0.0-beta.2)
# ---------------------------------------------------------------------------

PLAYLIST_STATE_LABELS = {
    "downloaded": "已下载", "pending": "待下载", "downloading": "下载中", "missing": "文件已移除",
}


def _print_playlist_summary(p: dict) -> None:
    print(f"{p.get('id', ''):<14} {p.get('name', '')}  共 {p.get('count', 0)} 首："
          f"已下载 {p.get('downloaded', 0)} / 待下载 {p.get('pending', 0)} / "
          f"下载中 {p.get('downloading', 0)} / 文件已移除 {p.get('missing', 0)}")


def _print_playlist_detail(pl: dict) -> None:
    sort = pl.get("sort") or {}
    print(f"{pl.get('name', '')}  [{pl.get('id', '')}]  共 {pl.get('count', 0)} 首")
    print(f"已下载 {pl.get('downloaded', 0)} / 待下载 {pl.get('pending', 0)} / "
          f"下载中 {pl.get('downloading', 0)} / 文件已移除 {pl.get('missing', 0)}  ·  "
          f"排序 {sort.get('mode', 'added')} {sort.get('dir', 'asc')}")
    for i, it in enumerate(pl.get("items") or [], 1):
        state = PLAYLIST_STATE_LABELS.get(it.get("state"), it.get("state") or "")
        print(f"  {i:02d}. [{state}] {it.get('name') or '?'} - {it.get('artist') or '?'}  "
              f"rid={it.get('rid') or '—'}  key={it.get('key', '')}")


def cmd_playlists(args) -> int:
    data = ac.get("/api/playlists")
    if args.json:
        out_json(data)
        return 0
    pls = data.get("playlists") or []
    if not pls:
        print("暂无播放列表")
        return 0
    for p in pls:
        _print_playlist_summary(p)
    return 0


def cmd_playlist(args) -> int:
    data = ac.get("/api/playlist?id=" + ac.quote(args.id))
    if args.json:
        out_json(data)
        return 0
    _print_playlist_detail(data.get("playlist") or {})
    return 0


def cmd_playlist_create(args) -> int:
    data = ac.post("/api/playlists", {"name": args.name})
    if args.json:
        out_json(data)
        return 0
    p = data.get("playlist") or {}
    print(f"已创建播放列表：{p.get('name', args.name)}  [{p.get('id', '')}]")
    return 0


def _playlist_items_from_args(args) -> list[dict]:
    items: list[dict] = []
    for rid in (getattr(args, "rids", None) or []):
        rid = str(rid).strip()
        if rid:
            items.append({"rid": rid})
    for path in (getattr(args, "path", None) or []):
        path = str(path).strip()
        if path:
            items.append({"path": path})
    return items


def cmd_playlist_add(args) -> int:
    items = _playlist_items_from_args(args)
    if not items:
        raise ac.ServiceError("需要提供至少一个 rid，或用 --path 指定本地曲库相对路径")
    data = ac.post("/api/playlist/add", {"id": args.id, "items": items})
    if args.json:
        out_json(data)
        return 0
    print(f"已加入 {data.get('added', 0)} 首（跳过重复 {len(data.get('skipped') or [])} 首）")
    sk = data.get("skipped") or []
    for s in sk[:10]:
        print(f"  跳过 {s.get('key', '')}（{s.get('reason', 'duplicate')}）")
    if data.get("playlist"):
        _print_playlist_summary(data["playlist"])
    return 0


def _resolve_playlist_key_tokens(pid: str, tokens: list[str]) -> list[str]:
    """Turn key-or-rid tokens into the list's actual item keys (unknown tokens pass through)."""
    detail = ac.get("/api/playlist?id=" + ac.quote(pid)).get("playlist") or {}
    items = detail.get("items") or []
    by_key = {str(it.get("key")) for it in items if it.get("key") is not None}
    by_rid: dict[str, list[str]] = {}
    for it in items:
        rid = str(it.get("rid") or "")
        if rid and it.get("key") is not None:
            by_rid.setdefault(rid, []).append(str(it.get("key")))
    out: list[str] = []
    for raw in tokens:
        token = str(raw).strip()
        if not token:
            continue
        if token in by_key:
            resolved = [token]
        elif token in by_rid:
            resolved = by_rid[token]
        else:
            resolved = [token]
        for k in resolved:
            if k not in out:
                out.append(k)
    return out


def cmd_playlist_remove(args) -> int:
    keys = _resolve_playlist_key_tokens(args.id, args.keys or [])
    data = ac.post("/api/playlist/remove", {"id": args.id, "keys": keys})
    if args.json:
        out_json(data)
        return 0
    print(f"已移除 {data.get('removed', 0)} 首，剩余 {data.get('count', '?')} 首（未删除本地音频文件）")
    return 0


def cmd_playlist_rename(args) -> int:
    data = ac.post("/api/playlist/rename", {"id": args.id, "name": args.name})
    if args.json:
        out_json(data)
        return 0
    p = data.get("playlist") or {}
    print(f"已重命名：{p.get('name', args.name)}  [{args.id}]")
    return 0


def cmd_playlist_clear(args) -> int:
    data = ac.post("/api/playlist/clear", {"id": args.id})
    if args.json:
        out_json(data)
        return 0
    print(f"已清空播放列表 {args.id} 的 {data.get('removed', 0)} 首条目（列表保留，未删除本地音频文件）")
    return 0


def cmd_playlist_delete(args) -> int:
    data = ac.post("/api/playlist/delete", {"id": args.id})
    if args.json:
        out_json(data)
        return 0
    print(f"已删除播放列表 {args.id}（只删列表数据，未删除本地音频文件）")
    return 0


def cmd_playlist_sort(args) -> int:
    body = {"id": args.id, "mode": args.mode, "dir": "desc" if args.desc else "asc"}
    data = ac.post("/api/playlist/sort", body)
    if args.json:
        out_json(data)
        return 0
    pl = data.get("playlist") or {}
    print(f"已按 {args.mode} {'降序' if args.desc else '升序'}排序播放列表 {args.id}")
    if pl:
        _print_playlist_detail(pl)
    return 0


def cmd_playlist_reorder(args) -> int:
    data = ac.post("/api/playlist/reorder", {"id": args.id, "keys": list(args.keys or [])})
    if args.json:
        out_json(data)
        return 0
    print(f"已按给定顺序重排播放列表 {args.id}（排序模式 → manual）")
    return 0


def cmd_playlist_download(args) -> int:
    data = ac.post("/api/playlist/download", {"id": args.id})
    job = data.get("job") or {}
    if args.json and not args.wait:
        out_json(data)
        return 0
    if not args.json:
        print(f"播放列表下载任务 {job.get('id', '')} 已创建（{_kind_label(job)}）：{_job_title(job)}  "
              f"({job.get('total', 0)} 首，排队 {data.get('queued', job.get('total', 0))}，"
              f"跳过 {data.get('skipped') or {}})")
        print(f"输出目录：{job.get('out_dir', '')}")
    if not args.wait:
        return 0
    snap = ac.wait_job(job["id"], timeout=args.timeout, interval=1.0,
                       on_tick=tick_printer(args.json, True))
    return finish_wait(snap, args.json)


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="kwdl",
        description=f"{APP_TITLE} · 命令行 / Agent 入口",
        epilog="四类能力：音乐搜索与下载 / 专辑搜索与下载 / 按歌词搜歌名 / 下载管理与配置。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("album-search", help="搜索专辑")
    s.add_argument("keyword")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_album_search)

    s = sub.add_parser("album", help="查看专辑详情与曲目")
    s.add_argument("ref", help="专辑 ID / 酷我专辑链接 / 专辑名关键词")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_album)

    s = sub.add_parser("album-download", help="下载专辑（整张或指定曲目）")
    s.add_argument("ref", help="专辑 ID / 酷我专辑链接 / 专辑名关键词")
    s.add_argument("--tracks", default=None, help="曲目序号，例如 1,3,5 或 2-6；默认整张")
    s.add_argument("--rids", default=None, help="按 rid 选择，例如 228908,238210")
    s.add_argument("--quality", default="auto", choices=QUALITIES,
                   help="auto(默认，最高音质自动降级) / flac / mp3_320 / mp3_128")
    s.add_argument("--lyric", action=argparse.BooleanOptionalAction, default=True, help="是否下载歌词（默认是）")
    s.add_argument("--overwrite", action=argparse.BooleanOptionalAction, default=False,
                   help="覆盖已存在文件（默认跳过已存在）")
    s.add_argument("--out", default=None, help="可选：本次覆盖输出根目录")
    s.add_argument("--wait", action="store_true", help="等待任务完成（阻塞）")
    s.add_argument("--timeout", type=float, default=1800.0, help="--wait 的最长等待秒数")
    s.add_argument("--json", action="store_true", help="输出机器可解析的 JSON")
    s.set_defaults(func=cmd_album_download)

    s = sub.add_parser("song-search", aliases=["search"], help="搜索单曲（别名：search）")
    s.add_argument("keyword", help="歌名 / 歌手 + 歌名，例如：周杰伦 晴天")
    s.add_argument("--limit", type=int, default=10, help="返回条数（1-30，默认 10）")
    s.add_argument("--json", action="store_true", help="输出机器可解析的 JSON")
    s.set_defaults(func=cmd_song_search)

    s = sub.add_parser("lyric-search", help="按歌词片段或关键词搜索歌名")
    s.add_argument("query", metavar="歌词", help="歌词片段或关键词，例如：从前从前有个人爱你很久")
    s.add_argument("--limit", type=int, default=10, help="返回条数（1-30，默认 10）")
    s.add_argument("--json", action="store_true", help="输出机器可解析的 JSON")
    s.set_defaults(func=cmd_lyric_search)

    s = sub.add_parser("song-download", help="下载单曲（rid 或关键词）")
    s.add_argument("keyword", nargs="?", default=None,
                   help="关键词（取搜索结果第一首）；纯数字自动按 rid 处理")
    s.add_argument("--rid", default=None)
    s.add_argument("--name", default=None)
    s.add_argument("--artist", default=None)
    s.add_argument("--quality", default="auto", choices=QUALITIES)
    s.add_argument("--lyric", action=argparse.BooleanOptionalAction, default=True)
    s.add_argument("--overwrite", action=argparse.BooleanOptionalAction, default=False)
    s.add_argument("--out", default=None)
    s.add_argument("--wait", action="store_true")
    s.add_argument("--timeout", type=float, default=1800.0)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_song_download)

    s = sub.add_parser("playlists", help="列出全部播放列表摘要")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlists)

    s = sub.add_parser("playlist", help="查看播放列表详情")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist)

    s = sub.add_parser("playlist-create", help="新建播放列表")
    s.add_argument("name")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_create)

    s = sub.add_parser("playlist-add", help="向播放列表添加曲目（rid 或 --path）")
    s.add_argument("id")
    s.add_argument("rids", nargs="*", help="歌曲 rid，可多个")
    s.add_argument("--path", action="append", default=[],
                   help="本地曲库相对路径（可重复，用于添加已下载的本地曲目）")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_add)

    s = sub.add_parser("playlist-remove", help="从播放列表移除条目（key 或 rid）")
    s.add_argument("id")
    s.add_argument("keys", nargs="+")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_remove)

    s = sub.add_parser("playlist-rename", help="重命名播放列表")
    s.add_argument("id")
    s.add_argument("name")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_rename)

    s = sub.add_parser("playlist-clear", help="清空播放列表条目（列表保留）")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_clear)

    s = sub.add_parser("playlist-delete", help="删除播放列表（不删本地音频文件）")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_delete)

    s = sub.add_parser("playlist-sort", help="排序播放列表")
    s.add_argument("id")
    s.add_argument("mode", choices=["added", "title", "artist", "manual"])
    s.add_argument("--desc", action="store_true", help="降序（默认升序）")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_sort)

    s = sub.add_parser("playlist-reorder", help="按给定 key 顺序重排（进入 manual）")
    s.add_argument("id")
    s.add_argument("keys", nargs="+")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_reorder)

    s = sub.add_parser("playlist-download", help="把播放列表待下载曲目建成 1 个下载任务")
    s.add_argument("id")
    s.add_argument("--wait", action="store_true")
    s.add_argument("--timeout", type=float, default=1800.0)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_playlist_download)

    s = sub.add_parser("job", help="查询任务状态（--watch 持续等待）")
    s.add_argument("id")
    s.add_argument("--watch", action="store_true")
    s.add_argument("--timeout", type=float, default=1800.0)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_job)

    s = sub.add_parser("jobs", help="最近任务列表")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_jobs)

    s = sub.add_parser("cancel", help="取消任务")
    s.add_argument("id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_cancel)

    s = sub.add_parser("config", help="查看 / 修改下载目录")
    s.add_argument("--out", default=None, help="设置新的下载根目录")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_config)

    s = sub.add_parser("guide", help="打印 Agent 接入信息（接口 / MCP / CLI）")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_guide)

    s = sub.add_parser("ping", help="发现或自动拉起本地服务，返回服务地址")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_ping)

    s = sub.add_parser("set-dir", help="修改默认下载目录")
    s.add_argument("path")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_set_dir)

    s = sub.add_parser("serve", help="在前台启动本地服务（等价于 server.py）")
    s.add_argument("--open", action="store_true")
    s.add_argument("--desktop", action="store_true", help="打开独立桌面窗口（A 方案）")
    s.set_defaults(func=cmd_serve)

    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except ac.ServiceError as e:
        if getattr(args, "json", False):
            out_json({"ok": False, "error": str(e), "code": e.code})
        else:
            print("ERROR:", e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n已中断（后台任务仍在运行，可用 `kwdl.py jobs` 查看）", file=sys.stderr)
        return 130


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    sys.exit(main())
