"""Kuwo music client extracted from 音阅 (com.masterj.fckmusic 1.3.2).

Implements the same request flow as the Android app:
  search     -> http://search.kuwo.cn/r.s?a=... (MusicApiRepository.C, response SearchResult)
  searchKey  -> https://kuwo.cn/openapi/v1/www/search/searchKey (MusicApiRepository.B)
  lyric      -> https://kuwo.cn/openapi/v1/www/lyric/getlyric (MusicApiRepository.o)
  url        -> custom-DES encrypted query -> https://nmobi.kuwo.cn/mobi.s?f=kuwo&q=... (MusicApiRepository.w/p)

Only Python standard library is required.
"""
from __future__ import annotations

import ast
import base64
import difflib
import html
import json
import os
import random
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from dataclasses import dataclass, field

from kuwo_des import KEY_PRIMARY, encrypt

UA = "okhttp/3.10.0"
SEARCH_URL = "http://search.kuwo.cn/r.s"
SEARCH_KEY_URL = "https://kuwo.cn/openapi/v1/www/search/searchKey"
LYRIC_URL = "https://kuwo.cn/openapi/v1/www/lyric/getlyric"
MOBI_URL = "https://nmobi.kuwo.cn/mobi.s?f=kuwo&q="
COVER_BASE = "https://img1.kuwo.cn/star/albumcover/"

# Z3.n enum: (name, query template)
PROFILES = {
    # ordinal 0 / KWPLAYER_HD_4_3 : carries br, format and full param set
    "KWPLAYER_HD_4_3": (
        "user=0&android_id=0&prod=kwplayerhd_ar_4.3.0.8&corp=kuwo&vipver=4.3.0.8"
        "&source=kwplayerhd_ar_4.3.0.8_tianbao_T1A_qirui.apk&notrace=0&type=convert_url2"
        "&rid={rid}&br={br}&format={fmt}"
        "&sig=0&priority=bitrate&loginUid=0&network=WIFI&loginSid=0&mode=down"
    ),
    # ordinal 1 / KWPLAYER_5_1_B : only format (no br)
    "KWPLAYER_5_1_B": (
        "user=0&corp=kuwo&source=kwplayer_ar_5.1.0.0_B_jiakong_vh.apk&p2p=1"
        "&type=convert_url2&sig=0&format={fmt}&rid={rid}"
    ),
}
# A1.g.j(Z3.n.f6210j) -> selected profile first, then the remaining enum values
DEFAULT_PROFILE_ORDER = ["KWPLAYER_5_1_B", "KWPLAYER_HD_4_3"]

_MINFO_RE = re.compile(r"level:(\w+),bitrate:(\d+),format:(\w+),size:(\d+\.\d+)([KMG]?b)")
_SIZE_UNIT = {"b": 1, "Kb": 1024, "Mb": 1024 ** 2, "Gb": 1024 ** 3}


class KuwoError(Exception):
    pass


@dataclass
class Quality:
    level: str
    bitrate: int
    format: str
    size: str
    size_bytes: int = 0


@dataclass
class Song:
    rid: str
    title: str
    artist: str
    album: str
    duration: int
    cover: str = ""
    qualities: list[Quality] = field(default_factory=list)

    def best(self, fmt: str | None = None, bitrate: int | None = None) -> Quality | None:
        qs = self.qualities
        if fmt:
            qs = [q for q in qs if q.format.lower() == fmt.lower()]
        if bitrate:
            qs = [q for q in qs if q.bitrate == bitrate]
        if not qs:
            return None
        return max(qs, key=lambda q: q.bitrate)


def _http_get(url: str, ua: str = UA, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _http_json(url: str, timeout: int = 25):
    return json.loads(_http_get(url, timeout=timeout).decode("utf-8", "replace"))


def _join_url(base: str, **params) -> str:
    return base + "?" + urllib.parse.urlencode(params)


def _parse_size(num: str, unit: str) -> int:
    return int(float(num) * _SIZE_UNIT.get(unit, 1))


def parse_minfo(minfo: str) -> list[Quality]:
    r"""Same regex as MusicApiRepository.C: level:(\w+),bitrate:(\d+),format:(\w+),size:(\d+\.\d+)([KMG]?b)."""
    out = []
    for level, bitrate, fmt, num, unit in _MINFO_RE.findall(minfo or ""):
        out.append(Quality(level, int(bitrate), fmt, f"{num}{unit}", _parse_size(num, unit)))
    return out


def _parse_abslist(items: list[dict]) -> list[Song]:
    songs = []
    for it in items:
        dur = it.get("DURATION") or "0"
        try:
            dur_i = int(dur)
        except ValueError:
            dur_i = 0
        cover = ""
        pic = it.get("web_albumpic_short") or ""
        if pic:
            cover = COVER_BASE + pic.replace("120/", "500/")
        songs.append(Song(
            rid=str(it.get("DC_TARGETID", "")),
            title=it.get("SONGNAME") or it.get("NAME") or "",
            artist=it.get("ARTIST", ""),
            album=it.get("ALBUM", ""),
            duration=dur_i,
            cover=cover,
            qualities=parse_minfo(it.get("MINFO", "")),
        ))
    return songs


def search_music(keyword: str, page: int = 1, page_size: int = 20) -> list[Song]:
    """MusicApiRepository.C -> S3.m.a : GET /r.s?all=<kw>&pn=<page-1>&rn=<size>&vipver=1&ft=music&encoding=utf8&rformat=json&mobi=1"""
    url = _join_url(
        SEARCH_URL, all=keyword, pn=page - 1, rn=page_size, vipver=1,
        ft="music", encoding="utf8", rformat="json", mobi=1,
    )
    data = _http_json(url)
    return _parse_abslist(data.get("abslist") or [])


def search_key(keyword: str) -> list[str]:
    """MusicApiRepository.B -> S3.m.b : searchKey?key=&httpsStatus=1 -> RELWORD=xxx\\r\\n..."""
    data = _http_json(_join_url(SEARCH_KEY_URL, key=keyword, httpsStatus=1))
    words = []
    for raw in (data.get("data") or []):
        m = re.search(r"RELWORD=(.*?)\r\n", raw)
        if m and m.group(1).strip():
            words.append(m.group(1).strip())
    return words


def _parse_mobi_response(text: str) -> tuple[str, str, str]:
    """Mirror MusicApiRepository.m(): returns (url, format, bitrate)."""
    if "260839262" in text:
        return "", "", ""
    fmt = ""
    m = re.search(r"(?:^|[\r\n])format=([^\r\n]+)", text)
    if m:
        fmt = m.group(1).strip()
    url = ""
    m = re.search(r"(?:^|[\r\n])url=([^\r\n]+)", text)
    if m:
        url = m.group(1).strip()
    else:
        m = re.search(r"(?:^|[?&])url=([^&\r\n]+)", text)
        if m:
            url = m.group(1).strip()
    br = ""
    m = re.search(r"(?:^|[\r\n])bitrate=([^\r\n]+)", text)
    if m:
        br = m.group(1).strip()
    return url, fmt, br


def get_download_url(rid: str, fmt: str = "mp3", bitrate: int = 128,
                     profile_order: list[str] | None = None) -> dict:
    """MusicApiRepository.p/w: iterate profiles, encrypt query with custom DES, GET mobi.s, check format."""
    profiles = profile_order or DEFAULT_PROFILE_ORDER
    last = ""
    for name in profiles:
        tpl = PROFILES[name]
        query = tpl.format(rid=rid, fmt=fmt, br=bitrate)
        enc = base64.b64encode(encrypt(query.encode("utf-8"), KEY_PRIMARY)).decode("ascii")
        url = MOBI_URL + urllib.parse.quote(enc, safe="")
        try:
            text = _http_get(url).decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = f"{name}: {e}"
            continue
        dl_url, resp_fmt, resp_br = _parse_mobi_response(text)
        last = f"{name}: raw={text[:200]!r}"
        if not dl_url:
            continue
        # kuwo answers invalid / unavailable rids with a tiny placeholder clip (bitrate=6, path /lx/resource/n3/)
        if resp_br.isdigit() and int(resp_br) < 16:
            last = f"{name}: placeholder response (bitrate={resp_br})"
            continue
        # app accepts when response format is empty or equals requested format (case-insensitive)
        if resp_fmt and resp_fmt.lower() != fmt.lower():
            continue
        return {
            "url": dl_url,
            "format": resp_fmt or fmt,
            "bitrate": int(resp_br) if resp_br.isdigit() else bitrate,
            "profile": name,
            "raw": text,
        }
    raise KuwoError(f"no download url for rid={rid} fmt={fmt}: {last}")


def get_lyric(rid: str) -> tuple[str, str]:
    """MusicApiRepository.o: getlyric?musicId=<rid> -> lrclist [{lineLyric,time}] -> (raw text, lrc text)."""
    data = _http_json(_join_url(LYRIC_URL, musicId=rid))
    lines = ((data.get("data") or {}).get("lrclist")) or []
    raw_lines, lrc_lines = [], []
    for ln in lines:
        text = ln.get("lineLyric", "")
        raw_lines.append(text)
        try:
            t = float(ln.get("time", "0"))
        except ValueError:
            t = 0.0
        lrc_lines.append("[%02d:%05.2f]%s" % (int(t // 60), t % 60, text))
    return "\n".join(raw_lines), "\n".join(lrc_lines)


_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')


def safe_name(s: str) -> str:
    return _ILLEGAL.sub("_", s).strip() or "untitled"


def download_file(url: str, path: str, ua: str = UA, progress: bool = True) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    tmp = path + ".part"
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                if total:
                    print(f"\r  {done/1048576:6.1f} / {total/1048576:.1f} MB ({done*100//total:3d}%)", end="", flush=True)
                else:
                    print(f"\r  {done/1048576:6.1f} MB", end="", flush=True)
    if progress:
        print()
    os.replace(tmp, path)
    return path


def download(song: Song | str, out_dir: str = ".", fmt: str = "mp3", bitrate: int = 128,
             name: str | None = None, with_lyric: bool = False,
             profile_order: list[str] | None = None) -> dict:
    """Resolve the direct URL and save audio (plus optional lyric) into out_dir."""
    os.makedirs(out_dir, exist_ok=True)
    rid = song.rid if isinstance(song, Song) else str(song)
    # pick the bitrate closest to the requested one among available qualities of that format
    if isinstance(song, Song) and song.qualities:
        cand = [q for q in song.qualities if q.format.lower() == fmt.lower()]
        if cand:
            best = min(cand, key=lambda q: abs(q.bitrate - bitrate))
            bitrate = best.bitrate
    info = get_download_url(rid, fmt=fmt, bitrate=bitrate, profile_order=profile_order)
    ext = info["format"] or fmt
    if name is None:
        if isinstance(song, Song):
            name = safe_name(f"{song.title} - {song.artist}")
        else:
            name = rid
    audio_path = os.path.join(out_dir, f"{name}.{ext}")
    download_file(info["url"], audio_path)
    result = {"audio": audio_path, "url": info["url"], "format": ext, "bitrate": info["bitrate"], "rid": rid}
    if with_lyric:
        try:
            _, lrc = get_lyric(rid)
            lrc_path = os.path.join(out_dir, f"{name}.lrc")
            with open(lrc_path, "w", encoding="utf-8") as f:
                f.write(lrc)
            result["lyric"] = lrc_path
        except Exception as e:  # noqa: BLE001
            result["lyric_error"] = str(e)
    return result


# ---------------------------------------------------------------------------
# Album support (used for batch download by album)
# ---------------------------------------------------------------------------

ALBUM_SEARCH_URL = "http://search.kuwo.cn/r.s"
ALBUM_INFO_URL = "https://wapi.kuwo.cn/api/www/album/albumInfo"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

# quality preference -> ordered (format, bitrate) candidates, first success wins
QUALITY_PREFS = ("auto", "flac", "mp3_320", "mp3_128")


@dataclass
class Album:
    albumid: str
    name: str
    artist: str
    track_count: int = 0
    pub: str = ""
    company: str = ""
    cover: str = ""
    info: str = ""
    lang: str = ""

    def brief(self) -> dict:
        return {
            "albumid": self.albumid, "name": self.name, "artist": self.artist,
            "track_count": self.track_count, "pub": self.pub,
            "company": self.company, "cover": self.cover,
            "info": self.info[:400], "lang": self.lang,
        }


@dataclass
class Track:
    rid: str
    name: str
    artist: str
    duration: int = 0
    track: int = 0
    has_lossless: bool | None = None

    def brief(self) -> dict:
        return {
            "rid": self.rid, "name": self.name, "artist": self.artist,
            "duration": self.duration, "track": self.track,
            "has_lossless": self.has_lossless,
        }


def _strip_html(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def extract_album_id(text: str) -> str:
    """Accept a bare album id, a kuwo album URL, or any string containing album_detail/<id>."""
    text = (text or "").strip()
    m = re.search(r"album_detail/(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"albumId=(\d+)", text)
    if m:
        return m.group(1)
    m = re.search(r"\d{2,}", text)
    return m.group(0) if m else ""


def search_album(keyword: str, page: int = 1, page_size: int = 12) -> list[Album]:
    """Album search: GET /r.s?st=album&ft=album -> albumlist[]."""
    url = _join_url(
        ALBUM_SEARCH_URL, st="album", all=keyword, pn=page - 1, rn=page_size,
        encoding="utf8", rformat="json", mobi=1, vipver=1, ft="album",
    )
    data = _http_json(url)
    out: list[Album] = []
    for a in data.get("albumlist") or []:
        cover = a.get("hts_img") or a.get("img") or ""
        cover = cover.replace("/240/", "/500/")
        try:
            cnt = int(a.get("musiccnt") or 0)
        except ValueError:
            cnt = 0
        out.append(Album(
            albumid=str(a.get("albumid") or a.get("id") or ""),
            name=_strip_html(a.get("name") or ""),
            artist=_strip_html(a.get("artist") or a.get("aartist") or ""),
            track_count=cnt,
            pub=(a.get("pub") or "")[:10],
            company=_strip_html(a.get("company") or ""),
            cover=cover,
            info=_strip_html(a.get("info") or ""),
            lang=a.get("lang") or "",
        ))
    return out


def _album_from_wapi(album_id: str) -> tuple[Album, list[Track]]:
    req_id = "".join(random.choice("abcdef0123456789") for _ in range(10))
    url = _join_url(ALBUM_INFO_URL, albumId=album_id, httpsStatus=1, reqId=req_id)
    req = urllib.request.Request(url, headers={
        "User-Agent": BROWSER_UA, "Accept": "application/json, text/plain, */*",
        "Referer": f"https://www.kuwo.cn/album_detail/{album_id}",
    })
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    if data.get("code") != 200 or not data.get("data"):
        raise KuwoError(f"albumInfo failed: code={data.get('code')} msg={data.get('msg') or data.get('message')}")
    d = data["data"]
    cover = (d.get("pic") or "").replace("/300/", "/500/")
    try:
        total = int(d.get("total") or 0)
    except (TypeError, ValueError):
        total = 0
    album = Album(
        albumid=str(d.get("albumid") or album_id),
        name=_strip_html(d.get("album") or ""),
        artist=_strip_html(d.get("artist") or ""),
        track_count=total,
        pub=(d.get("releaseDate") or "")[:10],
        cover=cover,
        info=_strip_html(d.get("albuminfo") or ""),
        lang=d.get("lang") or "",
    )
    tracks: list[Track] = []
    for i, m in enumerate(d.get("musicList") or [], 1):
        rid = str(m.get("rid") or str(m.get("musicrid") or "").replace("MUSIC_", ""))
        if not rid:
            continue
        hl = m.get("hasLossless")
        if isinstance(hl, str):
            hl = hl.lower() in ("1", "true")
        try:
            dur = int(m.get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0
        try:
            trk = int(m.get("track") or i)
        except (TypeError, ValueError):
            trk = i
        tracks.append(Track(
            rid=rid, name=_strip_html(m.get("name") or ""),
            artist=_strip_html(m.get("artist") or album.artist),
            duration=dur, track=trk,
            has_lossless=bool(hl) if hl is not None else None,
        ))
    return album, tracks


def _album_from_mobile(album_id: str) -> tuple[Album, list[Track]]:
    """Fallback: search.kuwo.cn/r.s?stype=albuminfo (python-literal response, includes MINFO)."""
    url = _join_url(
        "http://search.kuwo.cn/r.s", stype="albuminfo", albumid=album_id, client="kt",
        plat="pc", cluster=1, ver="mbox", show_copyright_off=1,
        vipver="MUSIC_8.1.2.0_W4", encoding="utf8",
    )
    raw = _http_get(url).decode("utf-8", "replace").strip()
    d = ast.literal_eval(raw)
    if not isinstance(d, dict) or not d.get("name"):
        raise KuwoError("mobile albuminfo empty")
    cover = (d.get("hts_img") or d.get("img") or "").replace("/240/", "/500/")
    album = Album(
        albumid=str(d.get("albumid") or album_id),
        name=_strip_html(d.get("name") or ""),
        artist=_strip_html(d.get("artist") or ""),
        track_count=int(d["musiccnt"]) if str(d.get("musiccnt") or "").isdigit() else 0,
        pub=(d.get("pub") or "")[:10],
        company=_strip_html(d.get("company") or ""),
        cover=cover,
        info=_strip_html(d.get("info") or ""),
        lang=d.get("lang") or "",
    )
    tracks: list[Track] = []
    for i, m in enumerate(d.get("musiclist") or [], 1):
        rid = str(m.get("musicrid") or "").replace("MUSIC_", "")
        if not rid:
            continue
        minfo = m.get("MINFO") or ""
        try:
            dur = int(m.get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0
        try:
            trk = int(m.get("track") or i)
        except (TypeError, ValueError):
            trk = i
        tracks.append(Track(
            rid=rid, name=_strip_html(m.get("name") or ""),
            artist=_strip_html(m.get("artist") or album.artist),
            duration=dur, track=trk,
            has_lossless=("format:flac" in minfo) if minfo else None,
        ))
    return album, tracks


def get_album(album_ref: str) -> tuple[Album, list[Track]]:
    """Album detail + track list. Primary: wapi.kuwo.cn/api/www/album/albumInfo; fallback: mobile albuminfo."""
    album_id = extract_album_id(album_ref)
    if not album_id:
        raise KuwoError("invalid album id")
    first_err: Exception | None = None
    try:
        album, tracks = _album_from_wapi(album_id)
        if tracks:
            return album, tracks
        first_err = KuwoError("album has no tracks")
    except Exception as e:  # noqa: BLE001
        first_err = e
    try:
        album, tracks = _album_from_mobile(album_id)
        if tracks:
            return album, tracks
        raise KuwoError("album has no tracks")
    except Exception as e:  # noqa: BLE001
        raise KuwoError(f"get_album({album_id}) failed: {e}; primary: {first_err}") from e


def quality_candidates(pref: str, has_lossless: bool | None = None) -> list[tuple[str, int]]:
    """Ordered (format, bitrate) attempts for a quality preference."""
    pref = pref or "auto"
    mp3 = [("mp3", 320), ("mp3", 128)]
    if pref == "flac":
        return [("flac", 2000)] + mp3
    if pref == "mp3_320":
        return mp3
    if pref == "mp3_128":
        return [("mp3", 128)]
    # auto: highest available, gracefully downgrade
    if has_lossless is False:
        return mp3
    return [("flac", 2000)] + mp3


def resolve_track_url(rid: str, pref: str = "auto", has_lossless: bool | None = None,
                      profile_order: list[str] | None = None) -> dict:
    """Try each candidate quality until one resolves; raises KuwoError with all attempts."""
    errs = []
    for fmt, br in quality_candidates(pref, has_lossless):
        try:
            return get_download_url(rid, fmt=fmt, bitrate=br, profile_order=profile_order)
        except KuwoError as e:
            errs.append(f"{fmt}/{br}: {str(e)[:160]}")
    raise KuwoError(" | ".join(errs))


# ---------------------------------------------------------------------------
# Lyric search (按歌词搜歌)
# ---------------------------------------------------------------------------
# 上游调研结论（详见 docs/歌词搜索调研.md）：酷我没有独立的歌词全文检索接口。
# 普通歌曲搜索 /r.s?all=<文本>&ft=music 会隐式命中歌词索引，因此这里先用多组
# 关键词召回候选，再并发 get_lyric 拉取歌词，逐行做归一化子串/相似度匹配、评分，
# 返回命中行与带上下文的片段。仅依赖标准库，不改变上方既有公开函数的行为。

# 轻量繁->简映射，用于抵消歌词/输入之间的繁简差异（只覆盖常见字，不求完整）。
_TRAD_SIMP = str.maketrans({
    "從": "从", "來": "来", "愛": "爱", "個": "个", "這": "这", "裡": "里", "裏": "里",
    "過": "过", "還": "还", "說": "说", "誰": "谁", "讓": "让", "時": "时", "間": "间",
    "後": "后", "會": "会", "對": "对", "開": "开", "關": "关", "無": "无", "為": "为",
    "爲": "为", "與": "与", "給": "给", "別": "别", "離": "离", "見": "见", "覺": "觉",
    "夢": "梦", "願": "愿", "聽": "听", "聲": "声", "長": "长", "門": "门", "問": "问",
    "聞": "闻", "風": "风", "雲": "云", "電": "电", "話": "话", "語": "语", "詩": "诗",
    "詞": "词", "寫": "写", "讀": "读", "書": "书", "畫": "画", "親": "亲", "遠": "远",
    "進": "进", "運": "运", "連": "连", "遲": "迟", "選": "选", "邊": "边", "達": "达",
    "遺": "遗", "憶": "忆", "懷": "怀", "戀": "恋", "憐": "怜", "淚": "泪", "滿": "满",
    "淺": "浅", "溫": "温", "灣": "湾", "濕": "湿", "燈": "灯", "煙": "烟", "燭": "烛",
    "燒": "烧", "熱": "热", "點": "点", "煩": "烦", "妳": "你", "牠": "它", "祂": "他",
    "麼": "么", "嗎": "吗", "囉": "啰", "著": "着", "睏": "困", "護": "护", "隨": "随",
    "處": "处", "於": "于", "並": "并", "卻": "却", "隻": "只", "臺": "台", "颱": "台",
    "髮": "发", "發": "发", "鬥": "斗", "醜": "丑", "衝": "冲", "種": "种", "眾": "众",
    "衆": "众", "蟲": "虫", "叢": "丛", "聰": "聪", "總": "总", "縱": "纵", "層": "层",
    "嘗": "尝", "場": "场", "廠": "厂", "車": "车", "徹": "彻", "塵": "尘", "陳": "陈",
    "稱": "称", "誠": "诚", "齒": "齿", "恥": "耻", "廚": "厨", "雛": "雏", "礎": "础",
    "儲": "储", "觸": "触", "傳": "传", "創": "创", "錘": "锤", "純": "纯", "辭": "辞",
    "錯": "错", "帶": "带", "貸": "贷", "擔": "担", "單": "单", "膽": "胆", "彈": "弹",
    "當": "当", "擋": "挡", "黨": "党", "蕩": "荡", "檔": "档", "導": "导", "島": "岛",
    "盜": "盗", "鄧": "邓", "敵": "敌", "顛": "颠", "調": "调", "釣": "钓", "疊": "叠",
    "釘": "钉", "頂": "顶", "訂": "订", "丟": "丢", "東": "东", "動": "动", "凍": "冻",
    "獨": "独", "賭": "赌", "斷": "断", "緞": "缎", "隊": "队", "噸": "吨", "頓": "顿",
    "奪": "夺", "墮": "堕", "額": "额", "鵝": "鹅", "惡": "恶", "餓": "饿", "兒": "儿",
    "爾": "尔", "罰": "罚", "閥": "阀", "範": "范", "販": "贩", "訪": "访", "紡": "纺",
    "飛": "飞", "誹": "诽", "廢": "废", "費": "费", "紛": "纷", "墳": "坟", "奮": "奋",
    "憤": "愤", "糞": "粪", "豐": "丰", "瘋": "疯", "鋒": "锋", "縫": "缝", "諷": "讽",
    "鳳": "凤", "膚": "肤", "輻": "辐", "撫": "抚", "輔": "辅", "婦": "妇", "負": "负",
    "復": "复", "複": "复", "縛": "缚", "該": "该", "鈣": "钙", "蓋": "盖", "尷": "尴",
    "趕": "赶", "崗": "岗", "槓": "杠", "閣": "阁", "鞏": "巩", "貢": "贡", "溝": "沟",
    "鉤": "钩", "構": "构", "購": "购", "夠": "够", "穀": "谷", "顧": "顾", "掛": "挂",
    "觀": "观", "館": "馆", "慣": "惯", "廣": "广", "歸": "归", "龜": "龟", "規": "规",
    "閨": "闺", "軌": "轨", "詭": "诡", "櫃": "柜", "貴": "贵", "滾": "滚", "鍋": "锅",
    "國": "国", "駭": "骇", "號": "号", "賀": "贺", "橫": "横", "恆": "恒", "轟": "轰",
    "紅": "红", "鴻": "鸿", "壺": "壶", "戶": "户", "華": "华", "嘩": "哗", "劃": "划",
    "壞": "坏", "歡": "欢", "環": "环", "緩": "缓", "換": "换", "喚": "唤", "黃": "黄",
    "揮": "挥", "輝": "辉", "毀": "毁", "匯": "汇", "彙": "汇", "繪": "绘", "賄": "贿",
    "穢": "秽", "擊": "击", "機": "机", "積": "积", "雞": "鸡", "績": "绩", "緝": "缉",
    "飢": "饥", "跡": "迹", "蹟": "迹", "嘰": "叽", "極": "极", "級": "级", "擠": "挤",
    "濟": "济", "計": "计", "記": "记", "紀": "纪", "際": "际", "繼": "继", "夾": "夹",
    "價": "价", "駕": "驾", "殲": "歼", "監": "监", "堅": "坚", "艱": "艰", "緘": "缄",
    "繭": "茧", "檢": "检", "減": "减", "簡": "简", "揀": "拣", "撿": "捡", "鹼": "碱",
    "鍵": "键", "艦": "舰", "劍": "剑", "漸": "渐", "濺": "溅", "踐": "践", "賤": "贱",
    "薦": "荐", "鑑": "鉴", "將": "将", "漿": "浆", "薑": "姜", "講": "讲", "獎": "奖",
    "槳": "桨", "蔣": "蒋", "醬": "酱", "嬌": "娇", "驕": "骄", "膠": "胶", "腳": "脚",
    "攪": "搅", "繳": "缴", "絞": "绞", "矯": "矫", "僥": "侥", "餃": "饺", "轎": "轿",
    "較": "较", "節": "节", "結": "结", "潔": "洁", "傑": "杰", "屆": "届", "僅": "仅",
    "緊": "紧", "錦": "锦", "謹": "谨", "勁": "劲", "盡": "尽", "驚": "惊", "經": "经",
    "頸": "颈", "淨": "净", "競": "竞", "鏡": "镜", "靜": "静", "糾": "纠", "舊": "旧",
    "駒": "驹", "舉": "举", "據": "据", "劇": "剧", "懼": "惧", "鋸": "锯", "颶": "飓",
    "捲": "卷", "決": "决", "絕": "绝", "軍": "军", "凱": "凯", "殼": "壳", "課": "课",
    "墾": "垦", "懇": "恳", "庫": "库", "褲": "裤", "誇": "夸", "塊": "块", "寬": "宽",
    "況": "况", "礦": "矿", "虧": "亏", "潰": "溃", "饋": "馈", "擴": "扩", "闊": "阔",
    "臘": "腊", "蠟": "蜡", "萊": "莱", "賴": "赖", "蘭": "兰", "欄": "栏", "攔": "拦",
    "籃": "篮", "藍": "蓝", "瀾": "澜", "攬": "揽", "覽": "览", "懶": "懒", "纜": "缆",
    "爛": "烂", "濫": "滥", "撈": "捞", "勞": "劳", "澇": "涝", "樂": "乐", "類": "类",
    "禮": "礼", "麗": "丽", "厲": "厉", "勵": "励", "礫": "砾", "歷": "历", "曆": "历",
    "瀝": "沥", "聯": "联", "蓮": "莲", "臉": "脸", "煉": "炼", "練": "练", "鏈": "链",
    "涼": "凉", "糧": "粮", "兩": "两", "諒": "谅", "輛": "辆", "遼": "辽", "療": "疗",
    "獵": "猎", "臨": "临", "鄰": "邻", "鱗": "鳞", "鈴": "铃", "靈": "灵", "嶺": "岭",
    "領": "领", "劉": "刘", "龍": "龙", "聾": "聋", "籠": "笼", "壟": "垄", "攏": "拢",
    "隴": "陇", "樓": "楼", "婁": "娄", "摟": "搂", "簍": "篓", "盧": "卢", "爐": "炉",
    "蘆": "芦", "顱": "颅", "廬": "庐", "魯": "鲁", "櫓": "橹", "陸": "陆", "錄": "录",
    "綠": "绿", "驢": "驴", "呂": "吕", "侶": "侣", "屢": "屡", "縷": "缕", "慮": "虑",
    "濾": "滤", "巒": "峦", "攣": "挛", "孿": "孪", "灤": "滦", "亂": "乱", "倫": "伦",
    "崙": "仑", "淪": "沦", "輪": "轮", "論": "论", "羅": "罗", "蘿": "萝", "邏": "逻",
    "籮": "箩", "騾": "骡", "絡": "络", "駱": "骆", "媽": "妈", "瑪": "玛", "碼": "码",
    "螞": "蚂", "罵": "骂", "買": "买", "麥": "麦", "賣": "卖", "邁": "迈", "脈": "脉",
    "蠻": "蛮", "饅": "馒", "貓": "猫", "錨": "锚", "貿": "贸", "沒": "没", "悶": "闷",
    "們": "们", "謎": "谜", "彌": "弥", "綿": "绵", "麵": "面", "廟": "庙", "滅": "灭",
    "閩": "闽", "鳴": "鸣", "銘": "铭", "謬": "谬", "畝": "亩", "納": "纳", "吶": "呐",
    "難": "难", "惱": "恼", "腦": "脑", "鬧": "闹", "餒": "馁", "內": "内", "擬": "拟",
    "膩": "腻", "釀": "酿", "鳥": "鸟", "寧": "宁", "紐": "纽", "農": "农", "濃": "浓",
    "諾": "诺", "歐": "欧", "毆": "殴", "鷗": "鸥", "嘔": "呕", "盤": "盘", "龐": "庞",
    "拋": "抛", "賠": "赔", "噴": "喷", "騙": "骗", "飄": "飘", "貧": "贫", "頻": "频",
    "評": "评", "憑": "凭", "潑": "泼", "頗": "颇", "鋪": "铺", "僕": "仆", "譜": "谱",
    "淒": "凄", "騎": "骑", "齊": "齐", "豈": "岂", "啟": "启", "氣": "气", "棄": "弃",
    "遷": "迁", "牽": "牵", "鉛": "铅", "謙": "谦", "簽": "签", "籤": "签", "錢": "钱",
    "鉗": "钳", "潛": "潜", "譴": "谴", "槍": "枪", "強": "强", "牆": "墙", "薔": "蔷",
    "搶": "抢", "橋": "桥", "喬": "乔", "僑": "侨", "翹": "翘", "竅": "窍", "竊": "窃",
    "欽": "钦", "寢": "寝", "輕": "轻", "傾": "倾", "請": "请", "慶": "庆", "窮": "穷",
    "趨": "趋", "區": "区", "驅": "驱", "軀": "躯", "權": "权", "詮": "诠", "勸": "劝",
    "確": "确", "饒": "饶", "擾": "扰", "繞": "绕", "認": "认", "紉": "纫", "絨": "绒",
    "榮": "荣", "軟": "软", "銳": "锐", "潤": "润", "灑": "洒", "薩": "萨", "賽": "赛",
    "傘": "伞", "喪": "丧", "騷": "骚", "掃": "扫", "澀": "涩", "殺": "杀", "紗": "纱",
    "篩": "筛", "曬": "晒", "刪": "删", "閃": "闪", "傷": "伤", "賞": "赏", "捨": "舍",
    "設": "设", "攝": "摄", "審": "审", "嬸": "婶", "腎": "肾", "滲": "渗", "勝": "胜",
    "繩": "绳", "聖": "圣", "師": "师", "獅": "狮", "屍": "尸", "識": "识", "實": "实",
    "蝕": "蚀", "勢": "势", "飾": "饰", "試": "试", "視": "视", "適": "适", "釋": "释",
    "壽": "寿", "獸": "兽", "綬": "绶", "輸": "输", "屬": "属", "術": "术", "樹": "树",
    "數": "数", "豎": "竖", "帥": "帅", "雙": "双", "稅": "税", "順": "顺", "碩": "硕",
    "飼": "饲", "鬆": "松", "聳": "耸", "訟": "讼", "頌": "颂", "誦": "诵", "擻": "擞",
    "蘇": "苏", "訴": "诉", "肅": "肃", "雖": "虽", "歲": "岁", "孫": "孙", "損": "损",
    "筍": "笋", "縮": "缩", "鎖": "锁", "態": "态", "貪": "贪", "攤": "摊", "灘": "滩",
    "癱": "瘫", "壇": "坛", "談": "谈", "譚": "谭", "歎": "叹", "嘆": "叹", "湯": "汤",
    "濤": "涛", "討": "讨", "騰": "腾", "題": "题", "體": "体", "條": "条", "貼": "贴",
    "鐵": "铁", "廳": "厅", "銅": "铜", "統": "统", "頭": "头", "圖": "图", "塗": "涂",
    "團": "团", "頹": "颓", "脫": "脱", "鴕": "鸵", "駝": "驼", "橢": "椭", "襪": "袜",
    "彎": "弯", "頑": "顽", "萬": "万", "網": "网", "圍": "围", "違": "违", "維": "维",
    "偉": "伟", "偽": "伪", "衛": "卫", "謂": "谓", "紋": "纹", "穩": "稳", "窩": "窝",
    "烏": "乌", "嗚": "呜", "誣": "诬", "蕪": "芜", "務": "务", "霧": "雾", "誤": "误",
    "犧": "牺", "習": "习", "襲": "袭", "戲": "戏", "係": "系", "細": "细", "蝦": "虾",
    "峽": "峡", "俠": "侠", "狹": "狭", "嚇": "吓", "纖": "纤", "鮮": "鲜", "閒": "闲",
    "閑": "闲", "賢": "贤", "鹹": "咸", "銜": "衔", "顯": "显", "險": "险", "現": "现",
    "縣": "县", "線": "线", "憲": "宪", "獻": "献", "鄉": "乡", "廂": "厢", "詳": "详",
    "響": "响", "項": "项", "銷": "销", "蕭": "萧", "瀟": "潇", "囂": "嚣", "曉": "晓",
    "蠍": "蝎", "協": "协", "脅": "胁", "諧": "谐", "攜": "携", "興": "兴", "繡": "绣",
    "鏽": "锈", "虛": "虚", "須": "须", "許": "许", "敘": "叙", "緒": "绪", "續": "续",
    "懸": "悬", "學": "学", "尋": "寻", "詢": "询", "訓": "训", "訊": "讯", "遜": "逊",
    "壓": "压", "鴉": "鸦", "鴨": "鸭", "亞": "亚", "訝": "讶", "閹": "阉", "嚴": "严",
    "巖": "岩", "顏": "颜", "鹽": "盐", "厭": "厌", "驗": "验", "揚": "扬", "陽": "阳",
    "楊": "杨", "瘍": "疡", "養": "养", "癢": "痒", "樣": "样", "瑤": "瑶", "搖": "摇",
    "遙": "遥", "謠": "谣", "藥": "药", "爺": "爷", "業": "业", "葉": "叶", "頁": "页",
    "醫": "医", "儀": "仪", "彞": "彝", "蟻": "蚁", "義": "义", "議": "议", "異": "异",
    "億": "亿", "藝": "艺", "譯": "译", "驛": "驿", "陰": "阴", "銀": "银", "飲": "饮",
    "隱": "隐", "應": "应", "櫻": "樱", "嬰": "婴", "鷹": "鹰", "營": "营", "螢": "萤",
    "蠅": "蝇", "贏": "赢", "穎": "颖", "喲": "哟", "擁": "拥", "傭": "佣", "踴": "踊",
    "湧": "涌", "優": "优", "憂": "忧", "遊": "游", "猶": "犹", "郵": "邮", "鈾": "铀",
    "誘": "诱", "餘": "余", "魚": "鱼", "漁": "渔", "娛": "娱", "獄": "狱", "預": "预",
    "譽": "誉", "鴛": "鸳", "淵": "渊", "園": "园", "員": "员", "圓": "圆", "緣": "缘",
    "悅": "悦", "閱": "阅", "躍": "跃", "隕": "陨", "暈": "晕", "韻": "韵", "雜": "杂",
    "災": "灾", "載": "载", "攢": "攒", "暫": "暂", "贊": "赞", "臟": "脏", "棗": "枣",
    "責": "责", "擇": "择", "則": "则", "澤": "泽", "賊": "贼", "贈": "赠", "軋": "轧",
    "閘": "闸", "詐": "诈", "債": "债", "氈": "毡", "斬": "斩", "盞": "盏", "嶄": "崭",
    "輾": "辗", "佔": "占", "戰": "战", "綻": "绽", "張": "张", "漲": "涨", "帳": "帐",
    "賬": "账", "脹": "胀", "轍": "辙", "針": "针", "偵": "侦", "診": "诊", "陣": "阵",
    "鎮": "镇", "爭": "争", "掙": "挣", "睜": "睁", "證": "证", "鄭": "郑", "織": "织",
    "執": "执", "職": "职", "紙": "纸", "幟": "帜", "質": "质", "終": "终", "鐘": "钟",
    "鍾": "钟", "腫": "肿", "軸": "轴", "皺": "皱", "晝": "昼", "驟": "骤", "諸": "诸",
    "豬": "猪", "囑": "嘱", "矚": "瞩", "駐": "驻", "築": "筑", "鑄": "铸", "專": "专",
    "磚": "砖", "轉": "转", "賺": "赚", "莊": "庄", "裝": "装", "妝": "妆", "壯": "壮",
    "狀": "状", "錐": "锥", "墜": "坠", "綴": "缀", "贅": "赘", "諄": "谆", "準": "准",
    "綜": "综", "蹤": "踪", "組": "组", "詛": "诅", "鑽": "钻", "幾": "几", "週": "周",
    "祕": "秘", "峯": "峰", "喫": "吃", "衹": "只", "儘": "尽", "嘍": "喽", "餵": "喂",
})

# 歌词头部常见的制作信息行（不是歌词正文），匹配时排除，避免“周杰伦”等提示词误命中。
_CREDIT_LINE_RE = re.compile(
    r"^\s*(?:作词|作詞|词|詞|作词人|作曲|曲|作曲人|编曲|編曲|编曲人|制作人|製作人|"
    r"制作|製作|监制|監製|出品人|出品|发行|發行|混音|母带|母帶|录音|錄音|录音师|錄音師|"
    r"录音棚|錄音棚|吉他|贝斯|貝斯|鼓|键盘|鍵盤|和声|和聲|和音|配唱|演唱|原唱|歌手|"
    r"专辑|專輯|词曲|詞曲|词/曲|曲/词|企划|企劃|统筹|統籌|宣传|宣傳|封面|设计|設計|"
    r"音乐统筹|音樂統籌|声乐指导|聲樂指導|制作统筹|製作統籌|人声编辑|人聲編輯|弦乐|"
    r"弦樂|指挥|指揮|演奏|版权|版權|ISRC|UPC|OP|SP)\s*[:：/]",
    re.I,
)

_LYRIC_QUERY_MAX = 6          # 单次歌词搜索最多发出的上游搜索请求数
_LYRIC_CANDIDATE_MAX = 30     # 最多校验的候选歌曲数（控制 get_lyric 并发量/耗时）
_LYRIC_SEARCH_TIMEOUT = 7.0   # 候选召回阶段总等待上限（秒）
_LYRIC_FETCH_TIMEOUT = 7.0    # 歌词拉取阶段总等待上限（秒）


def _norm_text(s: str) -> str:
    """匹配用归一化：NFKC + 繁->简 + 小写 + 只保留字母/数字/汉字（去标点与空白）。"""
    s = unicodedata.normalize("NFKC", s or "").translate(_TRAD_SIMP).lower()
    return "".join(ch for ch in s if ch.isalnum())


def _search_clean(s: str) -> str:
    """生成上游搜索关键词：NFKC + 繁->简 + 去标点符号，保留词间空格。"""
    s = unicodedata.normalize("NFKC", s or "").translate(_TRAD_SIMP)
    out = []
    for ch in s:
        if ch.isalnum():
            out.append(ch)
        elif ch.isspace():
            out.append(" ")
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _strip_outer_quotes(s: str) -> str:
    """去掉整句外层引号（中英文引号/书名号以外的常见引号），保留句内引号内容。"""
    s = (s or "").strip()
    pairs = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"),
             ("「", "」"), ("『", "』"), ("`", "`"))
    changed = True
    while s and changed:
        changed = False
        for a, b in pairs:
            if len(s) >= 2 and s.startswith(a) and s.endswith(b):
                s = s[1:-1].strip()
                changed = True
        if s and s[0] in "\"'“”‘’「」『』`":
            s = s[1:].lstrip()
            changed = True
        if s and s[-1] in "\"'“”‘’「」『』`":
            s = s[:-1].rstrip()
            changed = True
    return s


def _parse_lyric_query(q: str):
    """解析歌词搜索输入 -> (forms, hints, search_queries)。

    - forms: [(归一化歌词串, 权重)]，用于与歌词行比对评分；
    - hints: 歌名/歌手等提示（用于加权和提示优先的召回）；
    - search_queries: 发给普通歌曲搜索的候选关键词（已清洗、去重、限量）。
    支持：纯歌词、带引号、多行歌词、歌词+歌名/歌手提示（空格、-、歌名：/歌手：、《》）。
    """
    raw = unicodedata.normalize("NFKC", str(q or "")).strip()
    raw = _strip_outer_quotes(raw)
    if not _norm_text(raw):
        return None
    text = raw
    title_hints: list[str] = []
    artist_hints: list[str] = []

    def _collect(pattern, bucket):
        nonlocal text
        def repl(m):
            val = m.group(1).strip().strip("\"'“”‘’「」『』").strip("《》")
            if val:
                bucket.append(val)
            return " "
        text = pattern.sub(repl, text)

    _collect(re.compile(r"(?:歌名|歌曲名?|曲名|标题|title|song)\s*[:：]\s*([^\s,，;；|/]+)", re.I), title_hints)
    _collect(re.compile(r"(?:歌手|演唱者?|原唱|艺人|artist|singer)\s*[:：]\s*([^\s,，;；|/]+)", re.I), artist_hints)
    text = re.sub(r"(?:歌词|歌詞|lyrics?)\s*[:：]\s*", " ", text, flags=re.I)
    text = re.sub(r"^(?:歌词|歌詞|lyrics?)\s+", "", text.strip(), flags=re.I)

    def _angle(m):
        val = m.group(1).strip()
        if val:
            title_hints.append(val)
        return " "
    text = re.sub(r"《([^《》]{1,30})》", _angle, text)
    text = re.sub(r"\s+", " ", text).strip()
    if not _norm_text(text):
        text = " ".join((title_hints + artist_hints)[:1]).strip()
    if not _norm_text(text):
        return None

    lines = [ln.strip() for ln in re.split(r"[\r\n]+", text) if _norm_text(ln)]
    if not lines:
        return None
    tokens = [t for ln in lines for t in re.split(r"\s+", ln) if _norm_text(t)]
    main_line = max(lines, key=lambda x: len(_norm_text(x)))
    longest_token = max(tokens, key=lambda x: len(_norm_text(x))) if tokens else main_line
    main_norm = _norm_text(main_line)
    longest_norm = _norm_text(longest_token)
    # 只有中文占主导时才按“空格分词”推断歌名/歌手提示或拆出歌词子串；
    # 英文等空格分词语言把整行当作歌词，避免把普通单词当提示/独立片段误命中。
    norm_all = _norm_text(text)
    cjk_ratio = sum(1 for ch in norm_all if "\u4e00" <= ch <= "\u9fff") / max(1, len(norm_all))
    cjk_mode = cjk_ratio >= 0.35

    hints: list[str] = []
    for h in title_hints + artist_hints:
        if _norm_text(h):
            hints.append(h)
    # 只有存在“像歌词的较长片段(>=5字)”时，才把同一行的短词当作歌名/歌手提示，
    # 避免把纯歌词中的空格分词误当提示、也避免纯歌名/歌手输入被强行当歌词。
    if cjk_mode and len(tokens) >= 2 and len(longest_norm) >= 5:
        for t in tokens:
            tn = _norm_text(t)
            if t != longest_token and tn and len(tn) <= 10 and len(tn) < len(main_norm):
                hints.append(t)
    seen_h = set()
    uniq_hints = []
    for h in hints:
        hn = _norm_text(h)
        if hn and hn not in seen_h:
            seen_h.add(hn)
            uniq_hints.append(h)
    hints = uniq_hints

    full_text = " ".join(lines)
    full_norm = _norm_text(full_text)

    # --- 候选召回关键词（优先级从高到低） ---
    raw_queries: list[str] = []
    if hints:
        frag = longest_token if len(longest_norm) >= 5 else main_line
        raw_queries.append(" ".join(hints[:2]) + " " + frag)  # 提示前置，实测召回更准
    raw_queries.append(main_line)
    if cjk_mode and longest_norm != main_norm and len(longest_norm) >= 4:
        raw_queries.append(longest_token)
    if full_norm != main_norm:
        raw_queries.append(full_text)
    if len(lines) > 1:
        for ln in sorted(lines, key=lambda x: len(_norm_text(x)), reverse=True)[1:3]:
            ln_n = _norm_text(ln)
            if len(ln_n) >= 5 and ln_n != main_norm:
                raw_queries.append(ln)
    # 长句兜底：取首/尾短切片，避免整句过长导致搜索召回下降
    if cjk_mode and len(main_norm) > 20:
        raw_queries.append(main_norm[:12])
        raw_queries.append(main_norm[-12:])
    if cjk_mode and len(full_norm) > 28 and full_norm != main_norm:
        raw_queries.append(full_norm[:14])
        raw_queries.append(full_norm[-14:])

    queries: list[str] = []
    seen_q = set()
    for rq in raw_queries:
        sq = _search_clean(rq)
        if sq and sq not in seen_q:
            seen_q.add(sq)
            queries.append(sq)
        if len(queries) >= _LYRIC_QUERY_MAX:
            break
    if not queries:
        sq = _search_clean(raw)
        if sq:
            queries.append(sq)

    # --- 评分用的查询形式（长切片权重略低，避免只靠短切片拿满分） ---
    raw_forms: list[tuple[str, float]] = [(main_line, 1.0)]
    if cjk_mode and longest_norm != main_norm:
        raw_forms.append((longest_token, 1.0))
    if full_norm != main_norm:
        raw_forms.append((full_text, 0.98))
    if len(lines) > 1:
        for ln in sorted(lines, key=lambda x: len(_norm_text(x)), reverse=True)[1:3]:
            raw_forms.append((ln, 0.98))
    if cjk_mode and len(main_norm) > 20:
        raw_forms.append((main_norm[:12], 0.93))
        raw_forms.append((main_norm[-12:], 0.93))
    forms: list[tuple[str, float]] = []
    form_index: dict[str, int] = {}
    for txt, w in raw_forms:
        n = _norm_text(txt)
        if len(n) < 2:
            continue
        if n in form_index:
            i = form_index[n]
            forms[i] = (n, max(forms[i][1], w))
        else:
            form_index[n] = len(forms)
            forms.append((n, w))
    if not forms:
        return None
    return forms, hints, queries


def _lyric_match_lines(raw: str, title: str = "", artist: str = "") -> list[str]:
    """把 get_lyric 的原始文本拆成可匹配的歌词行：去空行、制作信息行、首行标题-歌手头。"""
    lines: list[str] = []
    title_n = _norm_text(title)
    title_core_n = _norm_text(re.split(r"[（(\-—–/]", title or "")[0])
    artist_n = _norm_text(artist)
    first = True
    for ln in (raw or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        is_first = first
        first = False
        if _CREDIT_LINE_RE.match(s):
            continue
        sn = _norm_text(s)
        if not sn:
            continue
        if is_first and len(s) <= 60:
            looks_header = (" - " in s or " – " in s or " — " in s or " -" in s or "- " in s)
            if looks_header and (
                (title_core_n and title_core_n in sn)
                or (title_n and title_n in sn)
                or (artist_n and artist_n in sn)
            ):
                continue
            # 首行就是歌名/歌名核心（如 '晴天(女声治愈版)'），没有“ - 歌手”的头部
            if sn == title_n or (title_core_n and sn == title_core_n):
                continue
        lines.append(s)
    return lines


def _match_lyric_score(qn: str, lines: list[str]) -> dict | None:
    """把一个归一化查询与候选歌词逐行匹配，返回 {base, coverage, ratio, idx, exact} 或 None。

    评分规则（base，0-100）：
      - 精确子串：整行完全相等 100；命中行内的子串 86~100（按查询覆盖命中行的比例）；
        跨行精确命中 94~100；短查询（<=6 字）按长度封顶 72/80/86/93，降低歧义。
      - 模糊匹配（仅 >=5 字）：68% * 最长公共子串覆盖率 + 32% * SequenceMatcher 相似度；
        要求覆盖率 >= 0.6 才接受。
    """
    if not qn or not lines:
        return None
    qlen = len(qn)
    norms = [_norm_text(x) for x in lines]
    full = "".join(norms)
    if not full:
        return None

    pos = full.find(qn)
    if pos >= 0:
        offsets = []
        acc = 0
        for n in norms:
            offsets.append((acc, acc + len(n)))
            acc += len(n)
        start, end = pos, pos + qlen
        overlaps = []
        for i, (a, b) in enumerate(offsets):
            ov = max(0, min(b, end) - max(a, start))
            if ov > 0:
                overlaps.append((i, ov))
        if not overlaps:
            return None
        idx = max(overlaps, key=lambda x: (x[1], -x[0]))[0]
        if len(overlaps) == 1:
            ln = len(norms[idx])
            if qlen == ln:
                base = 100.0
            elif qlen < ln:
                base = 100.0 * (0.86 + 0.14 * (qlen / max(1, ln)))
            else:
                # 查询比命中行还长：只命中了这一小行，按覆盖率明显降分（避免长句里
                # 偶然包含一句短歌词就拿到高分）。
                base = 100.0 * (0.05 + 0.95 * (ln / qlen))
        else:
            # 跨行精确命中：分数只取决于查询长度，不依赖候选歌词总长度
            # （否则歌词更短的翻唱版本会因为分母小反而压过原唱）。
            base = 100.0 * (0.94 + 0.06 * min(1.0, qlen / 30.0))
        if qlen <= 2:
            base = min(base, 72.0)
        elif qlen == 3:
            base = min(base, 80.0)
        elif qlen == 4:
            base = min(base, 86.0)
        elif qlen <= 6:
            base = min(base, 93.0)
        return {"base": base, "coverage": 1.0, "ratio": 1.0, "idx": idx, "exact": True}

    if qlen < 5:
        return None

    best = None
    targets = [(i, i, norms[i]) for i in range(len(norms)) if norms[i]]
    for i in range(len(norms) - 1):
        pair = norms[i] + norms[i + 1]
        if pair:
            targets.append((i, i + 1, pair))
    for a, b, target in targets:
        if len(target) > qlen * 3 + 4:
            continue
        sm = difflib.SequenceMatcher(None, qn, target, autojunk=False)
        m = sm.find_longest_match(0, qlen, 0, len(target))
        lcs = m.size
        if lcs < 3:
            continue
        coverage = lcs / qlen
        if coverage < 0.55:
            continue
        ratio = sm.ratio()
        base = 100.0 * (0.68 * coverage + 0.32 * ratio)
        if best is None or base > best["base"]:
            if a == b:
                idx = a
            else:
                split = len(norms[a])
                left = max(0, min(m.b + lcs, split) - min(m.b, split))
                right = lcs - left
                idx = a if left >= right else b
            best = {"base": base, "coverage": coverage, "ratio": ratio, "idx": idx, "exact": False}
    return best


def _make_lyric_snippet(lines: list[str], idx: int) -> str:
    """以命中行为中心，带前后各一句上下文（过长时截断），例如 '…上一句 / 命中行 / 下一句…'。"""
    if not lines:
        return ""
    idx = max(0, min(idx, len(lines) - 1))

    def clip(s: str, n: int) -> str:
        s = s.strip()
        return s if len(s) <= n else s[: n - 1].rstrip() + "…"

    parts = []
    if idx > 0:
        parts.append(clip(lines[idx - 1], 20))
    parts.append(clip(lines[idx], 56))
    if idx + 1 < len(lines):
        parts.append(clip(lines[idx + 1], 20))
    text = " / ".join(p for p in parts if p)
    if len(text) > 104:
        text = text[:103] + "…"
    return "…" + text + "…"


def _hint_bonus(hints: list[str], song: Song) -> float:
    """歌名/歌手提示加权（未封顶，供排序；展示分再封顶 100）。

    - 歌手精确匹配（artist_norm == hint）:+12；歌手包含提示:+6（“周杰伦&林俊杰”只得 +6）；
    - 歌名精确匹配（含去掉括号/横线后缀后的核心歌名）:+10；歌名包含提示:+3。
    多个提示（如歌名 + 歌手）可叠加；这样真正歌手/歌名不会被 “(cover: 周杰伦)” 盖过。
    """
    if not hints:
        return 0.0
    title_n = _norm_text(song.title)
    title_core_n = _norm_text(re.split(r"[（(\-—–/]", song.title or "")[0])
    artist_n = _norm_text(song.artist)
    bonus = 0.0
    for h in hints:
        hn = _norm_text(h)
        if len(hn) < 2:
            continue
        if artist_n and hn == artist_n:
            bonus += 12.0
        elif artist_n and hn in artist_n:
            bonus += 6.0
        if title_core_n and hn == title_core_n:
            bonus += 10.0
        elif title_n and hn == title_n:
            bonus += 10.0
        elif title_n and hn in title_n:
            bonus += 3.0
        elif title_n and len(title_n) >= 2 and title_n in hn:
            bonus += 3.0
    return bonus


# cover/串烧/拼盘/伴奏/变速等翻唱或二创标题：排序时轻微降权，避免压过原唱。
_COVER_TITLE_RE = re.compile(
    r"(?:cover|翻唱|串烧|串燒|拼盘|拼盤|联唱|聯唱|合集|合辑|合輯|medley|karaoke|"
    r"伴奏|纯音乐|純音樂|消音版|remix|dj版|变速版|變速版|加速版|降速版|降调版|降調版|"
    r"0\.8倍|0\.9倍|1\.1倍|1\.2倍|女声版|女聲版|女声治愈版|女声独唱版|男声版|童声版|"
    r"治愈版|深情版|钢琴版|吉他版|古筝版|二胡版|架子鼓版|口琴版|萨克斯版)",
    re.I,
)
_LIVE_TITLE_RE = re.compile(r"(?:live|现场|現場|演唱会|演唱會|音乐会|音樂會|巡回|巡迴)", re.I)


def _title_penalty(song: Song) -> float:
    """版本/翻唱类标题的排序降权：cover/串烧/伴奏等 -6，Live/现场类 -2，其余 0。"""
    title = song.title or ""
    if _COVER_TITLE_RE.search(title):
        return -6.0
    if _LIVE_TITLE_RE.search(title):
        return -2.0
    return 0.0


def _retry_call(fn, attempts: int = 2, delay: float = 0.35):
    """上游网络偶发失败时重试；最后一次异常原样抛出。"""
    last = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            if i + 1 < attempts:
                time.sleep(delay)
    raise last  # type: ignore[misc]


def search_lyric(q: str, limit: int = 10) -> list[dict]:
    """按歌词片段搜歌（同步返回 list[dict]，字段见 docs/产品重定位接口契约.md）。

    上游没有独立歌词全文检索接口：用普通歌曲搜索（all=<歌词片段>&ft=music，隐式命中
    歌词索引）多路召回候选，再并发 get_lyric 拉取歌词，做归一化子串/相似度匹配、
    评分并返回命中行与片段。空输入抛 KuwoError("请输入歌词片段或关键词")。
    """
    parsed = _parse_lyric_query(q)
    if parsed is None:
        raise KuwoError("请输入歌词片段或关键词")
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 10
    lim = max(1, min(lim, 30))
    forms, hints, queries = parsed
    if not forms or not queries:
        raise KuwoError("请输入歌词片段或关键词")

    # 1) 多路候选召回（并发，失败重试一次）
    search_errors: list[Exception] = []
    results_by_q: dict[int, list[Song]] = {}
    ex = ThreadPoolExecutor(max_workers=min(4, len(queries)))
    futs = {}
    for i, query in enumerate(queries):
        futs[ex.submit(_retry_call, lambda qq=query: search_music(qq, 1, 30), 2, 0.35)] = i
    try:
        for fut in as_completed(futs, timeout=_LYRIC_SEARCH_TIMEOUT):
            i = futs[fut]
            try:
                results_by_q[i] = fut.result() or []
            except Exception as e:  # noqa: BLE001
                search_errors.append(e)
    except FuturesTimeoutError:
        search_errors.append(KuwoError("search timeout"))
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

    lists = [results_by_q.get(i, []) for i in range(len(queries))]
    cands: list[Song] = []
    seen_rid = set()
    max_len = max((len(lst) for lst in lists), default=0)
    for rank in range(max_len):
        for lst in lists:
            if rank >= len(lst):
                continue
            s = lst[rank]
            if not s.rid or s.rid in seen_rid:
                continue
            seen_rid.add(s.rid)
            cands.append(s)
            if len(cands) >= _LYRIC_CANDIDATE_MAX:
                break
        if len(cands) >= _LYRIC_CANDIDATE_MAX:
            break
    if not cands:
        if search_errors and len(search_errors) == len(queries):
            raise KuwoError(f"歌词搜索失败：{search_errors[-1]}")
        return []

    # 2) 并发拉取歌词（失败重试一次；整体超时后使用已完成部分）
    lyric_map: dict[str, str] = {}
    ex2 = ThreadPoolExecutor(max_workers=min(8, len(cands)))
    futs2 = {}
    for s in cands:
        futs2[ex2.submit(_retry_call, lambda rid=s.rid: get_lyric(rid), 2, 0.25)] = s.rid
    try:
        for fut in as_completed(futs2, timeout=_LYRIC_FETCH_TIMEOUT):
            rid = futs2[fut]
            try:
                raw, _lrc = fut.result()
                lyric_map[rid] = raw or ""
            except Exception:  # noqa: BLE001
                continue
    except FuturesTimeoutError:
        pass
    finally:
        ex2.shutdown(wait=False, cancel_futures=True)

    # 3) 归一化匹配 / 评分 / 排序
    scored = []
    for rank, s in enumerate(cands):
        raw = lyric_map.get(s.rid, "")
        if not raw:
            continue
        lines = _lyric_match_lines(raw, s.title, s.artist)
        if not lines:
            continue
        best = None
        for qn, weight in forms:
            m = _match_lyric_score(qn, lines)
            if not m:
                continue
            base = m["base"] * weight
            if best is None or base > best["base"]:
                best = dict(m)
                best["base"] = base
        if not best:
            continue
        if best["exact"]:
            ok = best["base"] >= 60.0
        else:
            ok = best["coverage"] >= 0.6 and best["base"] >= 62.0
        if not ok:
            continue
        # 展示分：歌词匹配 base + 提示加分 - 版本降权，封顶 100；排序用未截断的 rank_score，
        # 避免“原唱 100、cover 也是 100”时只能按搜索名次打破平局。
        bonus = _hint_bonus(hints, s)
        penalty = _title_penalty(s)
        rank_score = best["base"] + bonus + penalty
        score = round(min(100.0, max(0.0, rank_score)), 1)
        qualities = [{
            "format": x.format, "bitrate": x.bitrate, "level": x.level,
            "size": x.size, "size_bytes": x.size_bytes,
        } for x in s.qualities]
        has_lossless = any(x.format.lower() == "flac" for x in s.qualities) if s.qualities else None
        item = {
            "rid": str(s.rid),
            "name": s.title,
            "title": s.title,
            "artist": s.artist or "",
            "album": s.album or "",
            "duration": int(s.duration or 0),
            "cover": s.cover or "",
            "has_lossless": has_lossless,
            "lyric_snippet": _make_lyric_snippet(lines, best["idx"]),
            "matched_line": lines[best["idx"]],
            "score": score,
            "qualities": qualities,
        }
        scored.append((item, rank, rank_score))
    scored.sort(key=lambda t: (-t[2], t[1], t[0]["rid"]))
    return [t[0] for t in scored[:lim]]
