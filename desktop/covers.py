#!/usr/bin/env python3
"""专辑封面解析 + 缓存（1.0.0-beta.2 增量，纯标准库）。

本地曲库 / 播放列表的播放器封面来源（按优先级）：
1) 同目录 sidecar 图片（cover.jpg / folder.jpg / front.jpg / album.jpg / 封面.jpg / <stem>.jpg）
2) 音频内嵌封面（ID3v2 APIC / FLAC PICTURE / MP4 covr）
3) 远程兜底：用 歌名+歌手（或 rid）经 kuwo.search_music 找到封面 URL 并下载
   （只允许 kuwo 域名；缓存到 desktop/cover_cache/，运行期数据不入库）

下载的音频本身通常不含内嵌封面；首次播放/显示时按需解析并缓存。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

APP_DIR = Path(__file__).resolve().parent
COVER_CACHE_DIR = APP_DIR / "cover_cache"
COVER_MAX_BYTES = 8 * 1024 * 1024
COVER_TIMEOUT = 15
COVER_NEG_TTL = 600

_LOCK = threading.Lock()
_KEY_LOCKS: dict[str, threading.Lock] = {}
_NEG: dict[str, float] = {}
_REMOTE_SEM = threading.BoundedSemaphore(3)
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def image_mime(data: bytes) -> str:
    """按魔数识别图片 MIME；不是可识别图片返回 ""。"""
    if not data:
        return ""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


_NORM_RE = re.compile(r"[\s\-_·.,，。!！?？'\"“”‘’()（）\[\]【】《》<>/\\]+")


def _norm(s: object) -> str:
    return _NORM_RE.sub("", str(s or "").casefold())


def _key_for(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8", "replace")).hexdigest()


# ---------------------------------------------------------------------------
# cache
# ---------------------------------------------------------------------------

def _cache_file(key: str, ext: str) -> Path:
    return COVER_CACHE_DIR / f"{key}.{ext}"


def _read_cache(key: str) -> tuple[bytes, str] | None:
    try:
        img = _cache_file(key, "img")
        if not img.is_file():
            return None
        data = img.read_bytes()
        if not data or len(data) > COVER_MAX_BYTES:
            return None
        mime = image_mime(data)
        if mime:
            return data, mime
    except OSError:
        return None
    return None


def _write_cache(key: str, data: bytes, mime: str, source: str) -> None:
    try:
        COVER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = COVER_CACHE_DIR / f"{key}.img.tmp"
        tmp.write_bytes(data)
        os.replace(str(tmp), str(_cache_file(key, "img")))
        try:
            _cache_file(key, "json").write_text(
                json.dumps({"mime": mime, "source": source, "ts": int(time.time())},
                           ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 1) sidecar image in the same folder
# ---------------------------------------------------------------------------

_SIDECAR_NAMES = ("cover", "folder", "front", "album", "封面")
_SIDECAR_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def find_sidecar(audio_path: str) -> tuple[bytes, str] | None:
    p = Path(audio_path)
    folder = p.parent
    stem = p.stem
    try:
        entries = {e.name.lower(): e.name for e in folder.iterdir() if e.is_file()}
    except OSError:
        return None
    names: list[str] = []
    for base in _SIDECAR_NAMES:
        for ext in _SIDECAR_EXTS:
            names.append(f"{base}{ext}")
    for ext in _SIDECAR_EXTS:
        names.append(f"{stem}{ext}")
    for cand in names:
        actual = entries.get(cand.lower())
        if not actual:
            continue
        fp = folder / actual
        try:
            size = fp.stat().st_size
            if size <= 0 or size > COVER_MAX_BYTES:
                continue
            data = fp.read_bytes()
        except OSError:
            continue
        mime = image_mime(data)
        if mime:
            return data, mime
    return None


# ---------------------------------------------------------------------------
# 2) embedded artwork
# ---------------------------------------------------------------------------

def _image_from_frame(frame: bytes) -> tuple[bytes, str] | None:
    """在 APIC/PIC frame 里定位图片字节（跳过 MIME/描述等变长前缀）。"""
    best = -1
    for magic in (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a", b"RIFF"):
        i = frame.find(magic)
        if i >= 0 and (best < 0 or i < best):
            best = i
    if best < 0:
        return None
    data = frame[best:].rstrip(b"\x00")
    mime = image_mime(data)
    if not mime:
        return None
    return data, mime


def _extract_id3v2(path: str) -> tuple[bytes, str] | None:
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            if len(head) < 10 or head[:3] != b"ID3":
                return None
            ver = head[3]
            size = ((head[6] & 0x7F) << 21) | ((head[7] & 0x7F) << 14) | ((head[8] & 0x7F) << 7) | (head[9] & 0x7F)
            if size <= 0 or size > 32 * 1024 * 1024:
                return None
            body = f.read(size)
    except OSError:
        return None
    if len(body) < 6:
        return None
    pos = 0
    if ver == 2:
        while pos + 6 <= len(body):
            fid = body[pos:pos + 3]
            fsize = int.from_bytes(body[pos + 3:pos + 6], "big")
            if fid == b"\x00\x00\x00" or fsize <= 0 or pos + 6 + fsize > len(body):
                break
            frame = body[pos + 6:pos + 6 + fsize]
            pos += 6 + fsize
            if fid == b"PIC":
                got = _image_from_frame(frame)
                if got:
                    return got
        return None
    while pos + 10 <= len(body):
        fid = body[pos:pos + 4]
        if fid == b"\x00\x00\x00\x00":
            break
        if ver >= 4:
            fsize = (((body[pos + 4] & 0x7F) << 21) | ((body[pos + 5] & 0x7F) << 14)
                     | ((body[pos + 6] & 0x7F) << 7) | (body[pos + 7] & 0x7F))
        else:
            fsize = int.from_bytes(body[pos + 4:pos + 8], "big")
        if fsize <= 0 or pos + 10 + fsize > len(body):
            break
        frame = body[pos + 10:pos + 10 + fsize]
        pos += 10 + fsize
        if fid == b"APIC":
            got = _image_from_frame(frame)
            if got:
                return got
    return None


def _parse_flac_picture(d: bytes) -> tuple[bytes, str] | None:
    try:
        pos = 4  # picture type
        mlen = int.from_bytes(d[pos:pos + 4], "big")
        pos += 4
        if mlen > 256 or pos + mlen > len(d):
            return None
        mime = d[pos:pos + mlen].decode("ascii", "ignore")
        pos += mlen
        dlen = int.from_bytes(d[pos:pos + 4], "big")
        pos += 4
        if dlen > 4096 or pos + dlen > len(d):
            return None
        pos += dlen + 16  # description + width/height/depth/colors
        n = int.from_bytes(d[pos:pos + 4], "big")
        pos += 4
        if n <= 0 or n > COVER_MAX_BYTES or pos + n > len(d):
            return None
        img = d[pos:pos + n]
        m = image_mime(img) or (mime if mime.startswith("image/") else "")
        if img and m:
            return img, m
    except Exception:  # noqa: BLE001
        return None
    return None


def _extract_flac_picture(path: str) -> tuple[bytes, str] | None:
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"fLaC":
                return None
            while True:
                hdr = f.read(4)
                if len(hdr) < 4:
                    return None
                last = bool(hdr[0] & 0x80)
                btype = hdr[0] & 0x7F
                length = int.from_bytes(hdr[1:4], "big")
                if length > 64 * 1024 * 1024:
                    return None
                if btype == 6:
                    data = f.read(length)
                    got = _parse_flac_picture(data)
                    if got:
                        return got
                    return None
                if last:
                    return None
                f.seek(length, 1)
    except OSError:
        return None


def _extract_mp4_covr(path: str) -> tuple[bytes, str] | None:
    try:
        with open(path, "rb") as f:
            data = f.read(min(os.path.getsize(path), 12 * 1024 * 1024))
    except OSError:
        return None
    idx = data.find(b"covr")
    while idx >= 0:
        j = data.find(b"data", idx, idx + 128)
        if j >= 4:
            atom_size = int.from_bytes(data[j - 4:j], "big")
            if 16 <= atom_size <= COVER_MAX_BYTES and j - 4 + atom_size <= len(data):
                img = data[j + 12:j - 4 + atom_size]
                mime = image_mime(img)
                if mime:
                    return img, mime
        idx = data.find(b"covr", idx + 4)
    return None


def extract_embedded_cover(path: str) -> tuple[bytes, str] | None:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        if ext == "mp3":
            return _extract_id3v2(path)
        if ext == "flac":
            return _extract_flac_picture(path)
        if ext in ("m4a", "mp4", "aac"):
            return _extract_mp4_covr(path)
    except Exception:  # noqa: BLE001
        return None
    return None


# ---------------------------------------------------------------------------
# 3) remote fallback (kuwo search -> cover URL -> download + cache)
# ---------------------------------------------------------------------------

def download_cover(url: str) -> tuple[bytes, str] | None:
    """只允许 kuwo 域名，避免把任意 URL 变成 SSRF。"""
    try:
        parsed = urlparse(str(url or ""))
        if parsed.scheme not in ("http", "https"):
            return None
        host = (parsed.hostname or "").lower()
        if not (host == "kuwo.cn" or host.endswith(".kuwo.cn")):
            return None
        req = urllib.request.Request(
            url, headers={"User-Agent": _UA, "Referer": "https://www.kuwo.cn/", "Accept": "image/*,*/*"})
        with urllib.request.urlopen(req, timeout=COVER_TIMEOUT) as r:
            data = r.read(COVER_MAX_BYTES + 1)
        if not data or len(data) > COVER_MAX_BYTES:
            return None
        mime = image_mime(data)
        if not mime:
            return None
        return data, mime
    except Exception:  # noqa: BLE001
        return None


def lookup_remote(rid: str = "", name: str = "", artist: str = "", album: str = "") -> tuple[bytes, str] | None:
    """用 歌名+歌手 搜 kuwo，优先精确 rid 命中，其次标题+歌手匹配，再下载封面。"""
    rid = str(rid or "").strip()
    name = str(name or "").strip()
    artist = str(artist or "").strip()
    album = str(album or "").strip()
    q = (name + " " + artist).strip() or name
    if not q:
        return None
    try:
        import kuwo  # 延迟导入，避免模块循环
        songs = kuwo.search_music(q, 1, 12)
    except Exception:  # noqa: BLE001
        return None
    best = None
    best_score = 0
    for s in songs or []:
        cover = str(getattr(s, "cover", "") or "").strip()
        if not cover:
            continue
        srid = str(getattr(s, "rid", "") or "")
        st = _norm(getattr(s, "title", ""))
        sa = _norm(getattr(s, "artist", ""))
        sal = _norm(getattr(s, "album", ""))
        sn, an, aln = _norm(name), _norm(artist), _norm(album)
        score = 0
        if rid and srid == rid:
            score += 100
        if sn and st and st == sn:
            score += 40
        elif sn and st and (sn in st or st in sn):
            score += 18
        if an and sa and (sa == an or an in sa or sa in an):
            score += 25
        if aln and sal and (aln in sal or sal in aln):
            score += 8
        if score <= 0:
            continue
        if score > best_score:
            best_score = score
            best = s
    if best is None:
        return None
    return download_cover(str(best.cover or ""))


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def get_cover(path: str | None = None, rid: str = "", name: str = "", artist: str = "",
              album: str = "") -> tuple[bytes, str] | None:
    """返回 (图片字节, mime)；找不到返回 None。绝不抛异常。"""
    path = str(path) if path else ""
    rid = str(rid or "").strip()
    name = str(name or "").strip()
    artist = str(artist or "").strip()
    album = str(album or "").strip()
    key = ""
    file_ok = bool(path) and os.path.isfile(path)
    if file_ok:
        try:
            st = os.stat(path)
            key = _key_for("path", os.path.normcase(os.path.abspath(path)),
                           int(st.st_mtime), int(st.st_size))
        except OSError:
            file_ok = False
    if not key and rid:
        key = _key_for("rid", rid, _norm(name), _norm(artist))
    if not key and name:
        key = _key_for("q", _norm(name), _norm(artist))
    if not key:
        return None
    cached = _read_cache(key)
    if cached:
        return cached
    with _LOCK:
        if _NEG.get(key, 0) > time.time():
            return None
        lk = _KEY_LOCKS.setdefault(key, threading.Lock())
    with lk:
        cached = _read_cache(key)
        if cached:
            return cached
        if _NEG.get(key, 0) > time.time():
            return None
        if file_ok:
            got = find_sidecar(path)
            if got is None:
                got = extract_embedded_cover(path)
            if got is not None:
                return got
        with _REMOTE_SEM:
            got = lookup_remote(rid=rid, name=name, artist=artist, album=album)
        if got:
            _write_cache(key, got[0], got[1], "remote")
            return got
        _NEG[key] = time.time() + COVER_NEG_TTL
        return None
