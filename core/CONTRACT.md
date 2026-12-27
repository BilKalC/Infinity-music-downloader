# 双端共享协议契约

本目录保存 Windows（Python）与 Android（Kotlin）两端必须保持一致的行为规范与回归向量。

## 1. 签名算法

- 直链请求参数 `q=` 由明文 query 经自定义 DES-ECB 加密后 Base64 得到。
- 密钥 `ylzsxkwm`（另有 `kwks&@69` 备用），S-box / P-box 为非标准表，见 `desktop/kuwo_des.py` 与 `_private/decompiled/src3/Z3.m.java`。
- **验收标准**：Kotlin 实现逐条通过 `vectors.json`，`ciphertext_b64` 完全一致。

## 2. 接口清单（以 desktop/kuwo.py 为准）

| 用途 | 地址 | 关键参数 |
|---|---|---|
| 搜索（歌曲/专辑） | `http://search.kuwo.cn/r.s` | `all=<kw>&st=song\|album&ft=album` |
| 热搜词 | `https://kuwo.cn/openapi/v1/www/search/searchKey` | — |
| 歌词 | `https://kuwo.cn/openapi/v1/www/lyric/getlyric` | `mid=<rid>` |
| 直链解析 | `https://nmobi.kuwo.cn/mobi.s?f=kuwo&q=<base64>` | q 为 DES 密文，响应含 `format`/`url` |
| 专辑详情（Web） | `https://wapi.kuwo.cn/api/www/album/albumInfo` | `Referer: https://www.kuwo.cn/album_detail/<id>` |
| 专辑详情（移动端兜底） | `http://search.kuwo.cn/r.s` | `stype=albuminfo&albumid=<id>&client=kt` |

## 3. 下载行为约定（双端一致）

- 音质按 `auto / flac / mp3_320 / mp3_128` 逐级降级，取 `url` 非空且 `format` 匹配或为空的候选。
- `bitrate < 16` 判定为无效 rid 返回的占位音频，必须报错而非落盘。
- 文件名保留曲目原始序号 `no/track`，格式 `<专辑名> - <歌手>/<序号> <歌名> - <歌手>.<ext>`。
- 同名 `.lrc` 歌词与音频一起保存；已存在文件默认跳过；同曲不同音质允许共存。
- 下载中断遗留 `.part`，取消任务时清理。

## 4. Android 差异（需单独实现）

- 目录选择用 SAF `ACTION_OPEN_DOCUMENT_TREE` + 持久化 URI 权限，替代 Windows `SHBrowseForFolderW`。
- 后台下载用 Foreground Service + 通知栏；任务队列持久化（Room/DataStore）。
- 明文 HTTP 在 Android 9+ 默认被禁，需 `network_security_config` 或改用 HTTPS。

## 5. v1.1.0 产品重定位扩展（单曲 / 歌词搜歌 / 多曲任务）

产品名：**Infinity Music Downloader（无限音乐下载器）**；本地服务 `APP_ID = "infinity-music-downloader"`，版本 `1.1.0`。旧 `kuwo-album-downloader` 仅用于旧实例迁移识别。完整 HTTP / CLI / MCP 接口见 `docs/产品重定位接口契约.md`。

### 5.1 搜索能力

- 单曲搜索：`GET /api/search/song?keyword=&page=&size=`，返回 `rid,name,title,artist,album,duration,cover,has_lossless,qualities`（`name` 与 `title` 同值；`qualities` 同原有 `MINFO` 解析结果）。
- 专辑搜索：`GET /api/search/album?keyword=&page=&size=` 与旧 `GET /api/album/search?q=` 对齐；专辑详情/曲目仍走 `GET /api/album?id=`。
- 按歌词搜歌名：`GET /api/search/lyric?q=&limit=`，返回按匹配度降序的 `songs[]`，每项含 `rid,name,artist,album,lyric_snippet,matched_line,score`（0–100）以及 `duration,cover,has_lossless,qualities`。

### 5.2 歌词搜索方案与上游结论

- 调研确认：原 App 搜索接口只有普通音乐搜索参数（`all/pn/rn/...&ft=music`），没有可用的独立歌词全文检索类型；`st=lyric` / `ft=lyric` 等实测不能作为歌词检索。
- 普通 `search_music()`（`ft=music`）会隐式命中歌词索引，能由歌词片段召回歌曲。因此实现为：解析输入（去外层引号，支持纯歌词、歌词+歌名/歌手提示、`歌名：/歌手：`、`《》`、多行）→ 多路 `search_music()` 召回候选（≤6 关键词、≤30 候选、并发）→ 并发 `get_lyric()` → 归一化（NFKC、去标点空白、小写、轻量繁简映射）后逐行/相邻两行精确子串与相似度匹配 → 评分排序。
- 评分基础分 0–100；歌名/歌手提示一致、cover/翻唱/串烧等版本因素会调整排序（输出 `score` 为截断到 0–100 的展示分）。无结果返回 `songs: []`；空输入返回 HTTP 400。已知限制：极冷门或无歌词曲目可能无结果；短片段歧义较大；不缓存结果。详见 `docs/歌词搜索调研.md`。

### 5.3 任务类型与输出约定

`POST /api/job` 统一支持 `kind: "album" | "song" | "songs"`（省略 `kind` 视为 `album`，旧请求体完全兼容）：

| kind | 请求体核心 | 输出目录 / 文件名 |
|---|---|---|
| `album` | `album{}` + `tracks[]`（可带 `no`） | `<out_root>/<专辑名 - 歌手>/<原曲目序号≥2位> <歌名> - <歌手>.<ext>`（保持原有约定） |
| `song` | `song{rid,name,artist,...}` | `<out_root>/<歌名 - 歌手>/01 <歌名> - <歌手>.<ext>`（沿用原单曲下载约定） |
| `songs` | `collection{name,artist}` + `tracks[]` | `<out_root>/<合集名 - 合集歌手>/01..N <歌名> - <歌手>.<ext>`（按提交顺序编号） |

三类任务共用同一任务队列、单任务并发限制（`BUSY`/HTTP 409）、进度/取消、跳过已存在、音质逐级降级、`bitrate < 16` 无效拦截、同名 `.lrc`、`.part` 中断清理；**下载行为约定不变**。任务快照新增 `kind`、`title`，保留旧 `album` 等字段。

### 5.4 双端同步注意

- Android 端后续需实现同等的单曲/多曲/专辑任务语义与歌词搜歌；歌词搜歌不能假定上游存在独立全文接口。
- 共享协议与接口变更以本节及 `docs/产品重定位接口契约.md` 为准；`vectors.json` 与 DES 算法不变。

## 6. v1.2.0 本地播放协议（PC 与 Android WebView 共用）

产品版本 `1.2.0`，`APP_ID` 不变。本地播放是**只读**能力：只播放下载目录 `out_dir` 中已存在的音频，不创建下载任务、不修改文件、不访问外部 URL。完整实现约定见 `docs/播放器接口契约.md`。

### 6.1 路径安全（`/api/audio`、`/api/lyric`、`/api/library` 共用）

- 请求参数 `path` 必须是 `out_dir` 根下的**相对路径**（推荐 `/` 分隔；PC 端兼容 `\`；Android 端统一 `/`）。
- 必须拒绝（HTTP 400）：空路径、NUL、任何 `..` 路径段、绝对路径（`/...`、`E:\...`、`C:/...`、UNC `\\server\share`）、带盘符路径、realpath 后不在 `out_dir` 内的路径（含符号链接逃逸）、不支持的扩展名。
- 响应中只返回 `/` 分隔的相对路径，不返回 Windows 绝对路径。
- Android 实现：在 SAF 授权树的根目录上做等价的规范化/前缀校验，拒绝越界路径；不得把 `content://` URI 直接暴露给前端 `<audio>`。

### 6.2 `GET /api/library`

- 递归列出 `out_dir` 内 `size > 0` 的音频文件（`mp3, flac, m4a, ogg, wav, aac`）及同名 `.lrc` 状态；忽略其他扩展名、`.part`、零字节文件、非普通文件；不跟随符号链接目录/越界链接。
- 返回 `{"ok":true,"count":N,"tracks":[{id,path,filename,folder,title,artist,album,ext,size,mtime,has_lyric,lyric_path}]}`。
- `path`/`id` 为 `/` 分隔相对路径；`title/artist` 由文件名解析（去开头曲目序号、按最后一个 ` - ` 拆分）；`album` 为文件夹名（根目录文件为 `本地曲库`）；`lyric_path` 无同名歌词时为 `null`。
- 排序：`folder`、`filename` 不区分大小写稳定排序。

### 6.3 `GET|HEAD /api/audio?path=<相对路径>`

- 仅允许 `out_dir` 内音频；`Content-Type`：`mp3→audio/mpeg`、`flac→audio/flac`、`m4a→audio/mp4`、`ogg→audio/ogg`、`wav→audio/wav`、`aac→audio/aac`。
- 无 `Range`：HTTP 200，`Accept-Ranges: bytes`、`Content-Length: size`，按块流式返回完整文件。
- 单段 `Range`（`bytes=start-end`、`bytes=start-`、`bytes=-suffix`）：HTTP 206 + `Content-Range: bytes start-end/size` + `Content-Length: end-start+1` + `Accept-Ranges: bytes`，按精确字节切片流式返回。
- 非法/越界/多段 Range：HTTP 416 + `Content-Range: bytes */size`；不存在 404；非法路径/扩展名 400。
- `HEAD` 返回与 GET 相同头、无 body。大文件不得整体读入内存；客户端中止时安静结束。

### 6.4 `GET /api/lyric?path=<相对音频或 .lrc 路径>`

- 传音频相对路径或同名 `.lrc` 相对路径均可；存在则 HTTP 200，`Content-Type: text/plain; charset=utf-8`，UTF-8 文本（去 BOM）；无同名 `.lrc` 返回 HTTP 200 空串（不是 404）；路径非法/扩展名不支持 400。

### 6.5 Android WebView 对应方案（本次不实现 Android，但契约先行）

- 同一套 `desktop/web/index.html` + vendored APlayer（MIT）可在 Android WebView 复用；Kotlin 用 `127.0.0.1` 本地 HTTP 服务实现等价的 `/api/library`、`/api/audio`（SAF `ParcelFileDescriptor` 流式读取并支持 Range 206）、`/api/lyric`。
- WebView 必须开启 `setJavaScriptEnabled(true)` 与 `setDomStorageEnabled(true)`（APlayer issue #226 历史坑）。
- 音频源必须走本地 HTTP Range 流，不能把 SAF `content://` URI 直接交给 `<audio src>`；前端只使用相对路径，不出现 `E:\` 等 Windows 专属路径/协议。
- 后续若需后台播放/通知栏/锁屏控制，Android 端用 `androidx/media`（Media3/ExoPlayer，Apache-2.0）+ ForegroundService/MediaSession，通过 JS Bridge 控制原生播放引擎；歌词可在 WebView 内复用 APlayer 内置 LRC，或按 LRC 语义在 Kotlin 自写解析。

## 7. v1.3.0 在线试听代理与原生播放内核

版本 `1.3.0`，`APP_ID` 不变；MCP 仍 10 个工具、CLI 无新增命令。前端播放内核从 APlayer 改为**原生 `<audio>` + `PlayerController` + 自绘 UI**，歌词改用本地 vendored **`lrc-file-parser` v2.5.0（MIT）**；`desktop/web/vendor/aplayer/` 已移除。完整接口见 `docs/播放器升级接口契约-v1.3.md`。

### 7.1 `GET|HEAD /api/stream?rid=<rid>&quality=<quality>`

- 在线试听**只读代理**：后端调用 `kuwo.resolve_track_url(rid, quality)` 解析直链并流式转发上游音频；**不向前端暴露上游直链、不落盘、不缓存音频、不创建 Job、不改 `/api/jobs` 或 `out_dir`**。
- `quality` 默认 `mp3_128`，仅允许 `mp3_128 / mp3_320 / flac`；`rid` 必填。参数非法 → HTTP 400 JSON。
- 正常返回：
  - 无 Range → 200，`Content-Type` 按实际格式归一化为 `audio/mpeg` / `audio/flac`，`Accept-Ranges: bytes`，`Content-Length`（上游提供时），按块流式转发。
  - 单段 Range（`bytes=start-end` / `bytes=start-` / `bytes=-suffix`）→ 206 + `Content-Range: bytes start-end/total` + `Content-Length: end-start+1` + `Accept-Ranges: bytes`。优先转发上游 206；若上游忽略 Range 返回 200，后端按客户端 Range 跳过/截断（需上游 Content-Length），否则明确错误。
  - 上游/客户端范围无效 → 416 + `Content-Range: bytes */total`（上游 416 缺总长时允许后端以 `Range: bytes=0-0` 探测总长）与空 body。
  - `HEAD` → 200，返回 `Content-Type`、`Accept-Ranges`、`Content-Length`（总长），无 body。
- 错误（发送音频头之前，JSON `{"ok":false,"error":"..."}`，非 2xx）：解析失败（含 `bitrate < 16` 占位响应）/上游连接失败/上游异常状态 → 502；错误体不包含上游直链、原始响应或堆栈。
- 超时与清理：上游请求带超时；无论正常结束、客户端切歌/seek 中止（BrokenPipe/Reset）或异常，都必须关闭上游响应，不留下半开连接、临时文件或 Job。
- Android：Kotlin 端实现等价 `/api/stream`（移植后的直链解析 + 本机 HTTP Range 代理，从网络流式转发，不写 SAF/本地文件）；不得把上游直链直接交给 WebView。

### 7.2 `GET /api/lyric?rid=<rid>`

- 存在 `rid` 参数时走在线歌词：调用 `kuwo.get_lyric(rid)` 返回带时间戳 LRC 文本，200 `text/plain; charset=utf-8`；无歌词 200 空串；`rid` 为空 400；上游失败 502 JSON。
- 无 `rid` 时保持 `/api/lyric?path=` 本地同名 `.lrc` 行为（含无歌词 200 空串与路径安全 400）；同时传 `rid` 与 `path` 时优先 `rid`。

### 7.3 前端与双端约定（v1.3.0）

- 唯一播放内核为原生 `<audio>`；`PlayerController` 统一封装 `load/play/pause/next/prev/seek/setVolume/getState/onEvent`，UI 只调用该层；`window.__imdPlayer.engine === "native"`。无 APlayer 依赖/文件。
- 播放队列两类音源：`local`（`/api/library` → `/api/audio?path=` + `/api/lyric?path=`）与 `online`（搜索/专辑/歌词结果行内试听 → `/api/stream?rid=&quality=` + `/api/lyric?rid=`）；两类队列均支持上一首/下一首。
- 在线试听默认 `mp3_128`；结果页当前音质为 `mp3_320`/`flac` 时可对应使用（`auto` → `mp3_128`）。
- 歌词由 `lrc-file-parser` 按 `audio.currentTime` 逐行高亮，支持点击歌词行跳转；本地/在线歌词均走本地相对 URL；无歌词显示「暂无歌词」。
- 试听/下载解耦：在线试听不创建 Job、不写文件；播放面板「下载此曲」是显式用户动作，走现有单曲下载入口，不自动加入播放列表、不自动切换播放；下载完成不自动入播放列表。
- 快速切歌/拖动/关闭窗口须处理 `audio.play()` Promise rejection（AbortError/NotAllowedError 等不成为未捕获异常），切歌/收起/刷新时清理 `audio.src` 与实例，避免孤儿 `<audio>`。
- Android：WebView + 本机 loopback 服务承载同一套 `web/index.html` + vendored `lrc-file-parser`；WebView 保持 `setJavaScriptEnabled(true)` 与 `setDomStorageEnabled(true)`；本地 `/api/audio` 用 SAF `ParcelFileDescriptor` Range 流，在线 `/api/stream` 由 Kotlin 代理；后续后台播放用 Media3/ExoPlayer + ForegroundService + JS Bridge。
