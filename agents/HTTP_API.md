# HTTP API 参考（v1.0.0）

Base URL 由 `python imd.py ping --json` 返回（当前本机 `http://127.0.0.1:8766`；默认端口 8765，被占用自动顺延，实际以 `desktop/config.json` 或 `ping` 为准）。服务只监听 `127.0.0.1`。

- 所有响应为 UTF-8 JSON；成功含 `"ok": true`，失败为非 2xx + `{"ok": false, "error": "...", "code"?: "..."}`。
- **例外**：`/api/audio` 与 v1.3.0 新增的 `/api/stream` 成功时返回音频字节流（`audio/*`，支持 `200`/`206`，`HEAD` 只返回响应头、无响应体）；`/api/lyric` 成功时返回 `text/plain; charset=utf-8`（无歌词时为 200 空串）。它们的 400/404/502 错误为 JSON；`416` 返回空响应体（`Content-Length: 0`）并带 `Content-Range: bytes */total`。
- 错误码：`BUSY`（已有任务在跑，HTTP 409）、`NO_JOB`（任务不存在/服务重启，HTTP 404）、上游检索/解析失败 HTTP 502、参数错误 HTTP 400、内部错误 HTTP 500。
- 同一时间只允许一个下载任务；下载中请勿调用 `/api/shutdown`。
- 旧端点保持向后兼容；新客户端推荐使用 `/api/search/*` 与带 `kind` 的 `POST /api/job`。
- **当前版本 `1.0.0`**（首个正式版；对外版本从 1.0.0 起，下文的 v1.2.0 / v1.3.0 / v1.4.0 为公开发布前的内部迭代号，仅作功能来源标注），`APP_ID` 仍为 `infinity-music-downloader`；五类能力：音乐搜索与下载、专辑搜索与下载、按歌词搜歌名、下载管理与配置、**播放与试听**（本地曲库播放 + 搜索/专辑/歌词结果行内在线试听）；1.0.0-beta.2 新增**播放列表**（混合型歌单、批量下载）。v1.2.0 的本地只读端点 `/api/library`、`/api/audio`、`/api/lyric?path=` 保持不变；v1.3.0 新增在线试听代理 `GET|HEAD /api/stream?rid=&quality=` 与在线歌词 `GET /api/lyric?rid=`，均不创建任务、不写文件、不落盘。v1.4.0 新增 AI 助手端点 `/api/assistant/{config,chat,reset,models}`（`/api/assistant/chat` 为 SSE）。1.0.0-beta.2 新增 `/api/playlist*` 全套与 `POST /api/assistant/confirm`（SSE 第 7 类事件 `confirm`）；**MCP 18 个工具（新增 8 个播放列表工具）、CLI 新增 `playlist-*` 子命令**。

## 端点总览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/ping` | 探活与服务识别：`{ok, app:"infinity-music-downloader", version:"1.0.0"}` |
| GET | `/api/config` | 读取下载目录、端口、默认下载质量（`out_dir`/`port`/`default_quality`；损坏时回退默认并带 `config_error`） |
| POST | `/api/config` | 修改下载目录与/或默认下载质量，body `{"out_dir":"...","default_quality":"flac"}`（创建并验证可写、原子写、写后读回校验、不覆盖损坏配置） |
| GET | `/ui-v2/assets/app/icon_app_A.ico` / `/favicon.ico` | 应用图标 ico（多尺寸 16–256，`image/x-icon`） |
| GET | `/api/agent/guide` | 运行时能力自描述（端点、18 个 MCP 工具、CLI 示例、任务体示例、`player` 对象、`playlists` 对象） |
| GET | `/api/search/song?keyword=&page=&size=` | **搜索单曲**（新） |
| GET | `/api/search/album?keyword=&page=&size=` | **搜索专辑**（新；也接受旧参数 `q`） |
| GET | `/api/album/search?q=&page=&size=` | 搜索专辑（旧端点，保留） |
| GET | `/api/search/lyric?q=&limit=` | **按歌词搜歌名**（新） |
| GET | `/api/album?id=&url=&ref=` | 专辑详情与曲目（`id` / `url` / `ref` 任一，可为专辑 ID、链接或关键词） |
| POST | `/api/job` | 创建下载任务：`kind: "album" \| "song" \| "songs"` |
| GET | `/api/jobs` | 最近 12 个任务（跨 Agent 共享，按创建时间倒序） |
| GET | `/api/job?id=<job_id>` | 任务快照（进度、计数、逐曲目 items）；**注意 `id` 是 query 参数** |
| POST | `/api/job/cancel` | 取消任务，body `{"id": "<job_id>"}` |
| POST | `/api/browse-folder` | 弹出 Windows 原生目录选择框，body `{"current": "..."}` → `{ok, cancelled, path}`（需人工交互） |
| POST | `/api/open-folder` | 在资源管理器打开目录：`{"id": "<job_id>"}`、`{"target": "out"}` 或 out_dir 下的 `{"path": "..."}` |
| POST | `/api/shutdown` | 关闭服务（下载中勿调用） |
| GET | `/api/library` | **本地曲库（v1.2.0，只读）**：列出 `out_dir` 内非空音频及同名 `.lrc` 状态 |
| GET / HEAD | `/api/audio?path=<相对路径>` | **本地音频流（v1.2.0，只读）**：200 全量 / 206 Range / 416 越界；`path` 仅限 `out_dir` 内相对路径 |
| GET | `/api/lyric?path=<相对路径>` | **本地同名歌词（v1.2.0，只读）**：200 UTF-8 文本；无歌词 200 空串；路径安全同上 |
| GET / HEAD | `/api/stream?rid=<rid>&quality=mp3_128` | **在线试听代理（v1.3.0，只读流）**：默认 `mp3_128`，允许 `mp3_320`/`flac`；200 全量 / 206 Range / 416 越界；后端代理，不落盘、不建 Job、不暴露上游直链 |
| GET | `/api/lyric?rid=<rid>` | **在线歌词（v1.3.0，只读）**：200 UTF-8 LRC；无歌词 200 空串；缺 rid 400；上游失败 502；`rid` 与 `path` 同传优先 `rid` |
| GET | `/api/assistant/config` | **AI 助手配置（v1.4.0）**：`{ok, configured, base_url, model, has_key}`（不含 api_key） |
| POST | `/api/assistant/config` | **保存 AI 助手配置（v1.4.0）**：`{base_url?, api_key?, model?, clear_key?}` |
| POST | `/api/assistant/chat` | **AI 对话（v1.4.0，SSE `text/event-stream`）**：`{id, message}` → 六类事件，`done`/`error` 后关流 |
| POST | `/api/assistant/reset` | **重置会话历史（v1.4.0）**：`{id}` → `{ok:true}` |
| POST | `/api/assistant/models` | **拉取上游模型列表（v1.4.0，可选）**：`{}` → `{ok:true, models:[{id, owned_by?, tool_call?}]}`；失败 502 |
| POST | `/api/assistant/confirm` | **AI 确认应答（1.0.0-beta.2）**：`{id, confirm_id, approve:true\|false}` → `{ok:true, accepted:true}`；无效 404、`approve` 非布尔 400 |
| GET | `/api/playlists` | **播放列表摘要（1.0.0-beta.2）**：`{ok, count, playlists:[{id,name,count,downloaded,pending,downloading,missing,created_at,updated_at,sort}]}`，不含 items |
| POST | `/api/playlists` | **新建播放列表（1.0.0-beta.2）**：`{name}` → `{ok, playlist}`；名称 1–40 字、≤50 个列表，非法 400 |
| GET | `/api/playlist?id=<id>` | **播放列表详情（1.0.0-beta.2）**：含 `items[]`（`key,rid,path,name,artist,album,duration,has_lossless,state,added_at,source`）与四态计数；不存在 404 |
| POST | `/api/playlist/rename` | 改名 `{id, name}` → `{ok, playlist}` |
| POST | `/api/playlist/delete` | 删除列表 `{id}` → `{ok:true}`（**不删任何本地音频文件**） |
| POST | `/api/playlist/add` | 加歌 `{id, items:[…]}` → `{ok, added, skipped, playlist}`；同列表 key 去重；`path` 必须在曲库内；≤500 首/列表 |
| POST | `/api/playlist/remove` | 移出 `{id, keys:[…]}` → `{ok, removed, count}` |
| POST | `/api/playlist/clear` | 清空条目 `{id}` → `{ok, removed}`（保留列表与 sort） |
| POST | `/api/playlist/sort` | 排序 `{id, mode:"added"\|"title"\|"artist"\|"manual", dir?}` → `{ok, playlist}`（立即落到 items 并落盘） |
| POST | `/api/playlist/reorder` | 手动顺序 `{id, keys:[…]}`（必须为全部 key 的排列，否则 400）→ `{ok:true}`，`sort={mode:"manual",dir:"asc"}` |
| POST | `/api/playlist/download` | **整列表批量下载（1.0.0-beta.2）**：待下载 → 1 个 `kind:"songs"` Job（文件夹=列表名，无 20 首上限）→ `{ok, job, queued, skipped}`；无待下载 400；BUSY 409 |

## 1. 搜索 API

### GET `/api/search/song?keyword=&page=&size=`

- `keyword` 必填；`page` 默认 1；`size` 默认 12，范围 1–30。
- 成功响应：

```json
{
  "ok": true,
  "keyword": "晴天",
  "page": 1,
  "size": 12,
  "songs": [
    {
      "rid": "228908",
      "name": "晴天",
      "title": "晴天",
      "artist": "周杰伦",
      "album": "叶惠美",
      "duration": 269,
      "cover": "https://...",
      "has_lossless": true,
      "qualities": [
        {"format": "flac", "bitrate": 2000, "level": "flac", "size": "25.0Mb", "size_bytes": 26214400}
      ]
    }
  ]
}
```

- `name` 为规范字段；`title` 为兼容别名，值相同。`has_lossless` 为 `true/false/null`（无音质信息时为 `null`）。
- `qualities[]`：`format`（如 `flac`/`mp3`）、`bitrate`（Kbps）、`level`（`flac`/`mp3_320`/`mp3_128` 等）、`size`（展示文本）、`size_bytes`（字节数）。
- 缺少 `keyword` → HTTP 400 `{"ok":false,"error":"缺少搜索关键词 keyword"}`。

### GET `/api/search/album?keyword=&page=&size=`

- 与旧 `/api/album/search` 返回相同的 `albums[]`；同时接受 `keyword`（新）或 `q`（旧）。`page` 默认 1；`size` 默认 12，范围 1–30。
- 成功响应：`{"ok": true, "keyword": "...", "page": 1, "size": 12, "albums": [...]}`。
- `albums[]` 字段：`albumid`、`name`、`artist`、`track_count`、`pub`（发行日期）、`company`、`cover`、`info`、`lang`。
- 旧 `GET /api/album/search?q=<kw>&page=&size=` 完全保留，响应同上。

### GET `/api/search/lyric?q=&limit=`

- `q` 必填（支持纯歌词片段、歌词 + 歌名/歌手提示、带引号句子）；空输入 HTTP 400 `{"ok":false,"error":"请输入歌词片段或关键词"}`。
- `limit` 默认 10，范围 1–30。
- 成功响应：

```json
{
  "ok": true,
  "query": "从前从前有个人爱你很久",
  "limit": 10,
  "count": 1,
  "songs": [
    {
      "rid": "228908",
      "name": "晴天",
      "title": "晴天",
      "artist": "周杰伦",
      "album": "叶惠美",
      "duration": 269,
      "cover": "",
      "has_lossless": true,
      "lyric_snippet": "…从前从前 有个人爱你很久…",
      "matched_line": "从前从前 有个人爱你很久",
      "score": 96.5,
      "qualities": []
    }
  ]
}
```

- `score` 为 0–100 的匹配度，结果按降序；`lyric_snippet` 为命中歌词片段，`matched_line` 为命中的原始歌词行；`qualities` 可能为空数组。
- 无结果时仍为 `ok:true, songs:[]`，并附 `message` 提示换更完整歌词或加歌名/歌手。
- 结果可直接用 `rid` 调 `POST /api/job`（`kind:"song"`）下载。调研与匹配方案见 `docs/歌词搜索调研.md`。

### GET `/api/album?id=&url=&ref=`

- `id`（或 `url` / `ref`）可为专辑 ID、专辑链接（`https://www.kuwo.cn/album_detail/1293`）或专辑名关键词（取搜索第一条，`matched_by="keyword_search"`）。
- 成功响应：`{ok, matched_by, album:{albumid,name,artist,track_count,pub,company,cover,info,lang,total}, tracks:[{rid,name,artist,duration,track,has_lossless}]}`。
- 缺参 HTTP 400；无结果 HTTP 502。

## 2. 任务 API

### POST `/api/job`

统一支持 `kind: "album" | "song" | "songs"`；**省略 `kind` 视为 `album`**（完全向后兼容旧客户端）；其他值 → HTTP 400 `{"ok":false,"error":"kind 仅支持 song、songs 或 album"}`。

通用字段：`quality ∈ {"auto","flac","mp3_320","mp3_128"}`（非法值按 `auto` 处理）；`lyric` 默认 `true`；`overwrite` 默认 `false`；`out_dir` 可选（本次覆盖默认根目录，须为绝对路径或可解析路径）；`tracks` 最多 500 首；任一曲目缺少 `rid` → HTTP 400。

#### album（旧格式保留）

```json
{
  "kind": "album",
  "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦", "cover": ""},
  "tracks": [
    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": true, "no": 3}
  ],
  "quality": "auto",
  "lyric": true,
  "overwrite": false,
  "out_dir": null
}
```

- 需要 `album` 对象 + 非空 `tracks`；`no` 为原曲目序号（缺省按提交位置 1..N）。
- 保存到 `<out_root>/<专辑名 - 歌手>/<原曲目序号(至少2位)> <歌名> - <歌手>.<ext>`；`.lrc` 同名。曲目序号保持 `no/track`（只下部分曲目时仍保留原专辑位置，如 `03`、`05`）。

#### song（单曲）

```json
{
  "kind": "song",
  "song": {"rid": "228908", "name": "晴天", "artist": "周杰伦", "album": "叶惠美", "duration": 269, "has_lossless": true},
  "quality": "auto",
  "lyric": true,
  "overwrite": false,
  "out_dir": null
}
```

- 保存到 `<out_root>/<歌名 - 歌手>/01 <歌名> - <歌手>.<ext>`；同名 `.lrc`。
- 缺少 `song` 对象或 `song.rid` → HTTP 400。

#### songs（多曲批量）

```json
{
  "kind": "songs",
  "collection": {"name": "单曲合集", "artist": "", "cover": ""},
  "tracks": [
    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": true},
    {"rid": "238210", "name": "以父之名", "artist": "周杰伦", "duration": 342, "has_lossless": true}
  ],
  "quality": "auto",
  "lyric": true,
  "overwrite": false,
  "out_dir": null
}
```

- `collection` 可省略；默认 `name="单曲合集"`、`artist=""`（也接受顶层 `name` 作为合集名）。
- 保存到 `<out_root>/<collection.name - collection.artist>/01 <歌名> - <歌手>.<ext>`，按提交顺序编号 `01..N`；同名 `.lrc`。

#### 通用约束与响应

- 所有任务共用同一任务队列、单任务并发限制、进度/取消/跳过已存在/音质降级/`.part` 清理机制。
- 已有任务运行时返回 **HTTP 409** `{"ok":false,"code":"BUSY","error":"已有下载任务进行中（<title>），请等待完成或先取消。"}`。
- 成功返回 `{"ok": true, "job": <snapshot>}`。

#### Job snapshot 字段

- 原有字段：`id`、`status`、`album`、`quality`、`lyric`、`overwrite`、`out_root`、`out_dir`、`created`、`started_at`、`finished_at`、`counts`、`finished`、`total`、`progress`、`current`、`items`。
- 新增：`kind`（`album|song|songs`）、`title`（展示标题：单曲 `歌名 - 歌手`；专辑 `专辑名 - 歌手`；多曲为合集名）。
- `album` 仍存在：专辑为真实专辑；`song` 为 `{albumid:"",name:歌名,artist:歌手,cover}`；`songs` 为 `{albumid:"",name:合集名,artist:合集歌手,cover}`，供旧客户端兼容。
- `status`：`queued → running → completed | cancelled`。
- `counts`：`done`、`skipped`、`failed`、`cancelled`、`pending`、`resolving`、`downloading`；`finished = done + skipped + failed + cancelled`；`progress` 为 0–100。
- `current`：正在解析/下载的曲目摘要（无则为 `null`）。
- `items[]`：`index`（专辑为原曲目序号，单曲/多曲为 01..N）、`rid`、`title`、`artist`、`duration`、`has_lossless`、`status`（`pending | resolving | downloading | done | skipped | failed | cancelled`）、`percent`、`bytes`、`total`、`speed`、`format`、`bitrate`、`path`、`lyric_path`、`error`、`note`。

### 其余任务接口

- `GET /api/job?id=<job_id>` → `{"ok": true, "job": <snapshot>}`；不存在 → HTTP 404 `{"ok":false,"code":"NO_JOB","error":"任务不存在（服务可能已重启）"}`。
- `GET /api/jobs` → `{"ok": true, "jobs": [<snapshot>, ...]}`（最近 12 个，倒序）。
- `POST /api/job/cancel`，body `{"id": "<job_id>"}` → `{"ok": true, "job": <snapshot>}`；当前曲目中止并清理 `.part`，剩余曲目标记 `cancelled`；不存在 → 404 `NO_JOB`。
- `GET /api/config` → `{"ok": true, "config": {"out_dir": "...", "port": 8766, "default_quality": "auto"}}`；`default_quality ∈ auto|flac|mp3_320|mp3_128`。若磁盘上的配置文件损坏/不可读：**不覆盖原文件**，GET 仍返回 200 但为默认值并附 `config_error`（界面/调用方据此提示）。
- `POST /api/config`，body 可单独或同时给 `{"out_dir": "...", "default_quality": "flac"}` → 目录创建并写入 `.write_test` 验证可写；质量非法 → 400；无更新项 → 400。**锁内读磁盘→合并更新（保留 assistant 等未知顶层键）→ 原子写→写后读回校验**；配置文件损坏时拒绝写入（500 `code:"CONFIG_INVALID"`/`CONFIG_UNREADABLE`，原文件保持不动）。成功返回 `{"ok": true, "config": {out_dir, port, default_quality}}`（绝不返回 assistant）。
- `POST /api/job` 省略 `quality`（或空串）时使用配置的 `default_quality`；`POST /api/playlist/download` 同样使用它；显式传 `quality` 优先。
- `GET /api/asset/app-icon.ico` 不提供；应用图标静态资源为 `/ui-v2/assets/app/icon_app_A.ico`，`/favicon.ico` 返回同一 ico。
- `POST /api/browse-folder`，body `{"current": "<当前目录>"}` → `{"ok": true, "cancelled": false, "path": "..."}`；取消时 `cancelled:true, path:""`。仅适合交互式桌面会话。
- `POST /api/open-folder`，body `{"id": "<job_id>"}` 或 `{"target": "out"}` 或 out_dir 下的 `{"path": "..."}` → `{"ok": true, "path": "..."}`。
- `POST /api/shutdown` → `{"ok": true}`，随后服务退出（会取消进行中的任务）。

## 3. 本地曲库与播放 API（v1.2.0，只读）

这三个端点供桌面界面、Android WebView 或其他本地客户端读取本地曲库、流式播放已存在的音频与读取同名歌词。它们**只读取 `out_dir` 内的本地文件**：不创建任务、不触发下载、不修改文件、不访问在线直链。本地播放本身是前端界面能力；v1.3.0 新增的在线试听代理与在线歌词见第 4 节。v1.2.0 时 MCP 仍 10 个工具，CLI 无新增命令（1.0.0-beta.2 起 MCP 18 个工具、CLI 新增 `playlist-*` 子命令）。

### 3.1 路径安全（三个端点共用）

- `path` 是**相对 `out_dir` 根目录的路径**，推荐 `/` 分隔，服务端同时兼容 `\`；响应中的相对路径统一为 `/` 分隔，不返回 Windows 绝对路径。
- 以下情况一律 **HTTP 400**，响应 `{"ok":false,"error":"..."}`：
  - 空路径、含 NUL 的路径；
  - 任何 `..` 路径段；
  - 绝对路径（`E:\...`、`C:/...`、`/...`、`\\server\share`）或带盘符的路径；
  - 规范化 / realpath 后不在 `out_dir` 根内的路径（含符号链接逃逸）；
  - 不支持的扩展名。
- 文件不存在或不是普通文件：**HTTP 404**（JSON 错误）。例外：`/api/lyric` 在路径合法但无同名 `.lrc` 时返回 **HTTP 200 空串**。
- `path` 参数需 URL 编码（curl 可用 `-G --data-urlencode`，或手动把中文、空格、`/` 等编码）。

### 3.2 `GET /api/library`

列出 `out_dir` 下所有已存在且非空的本地音频（`mp3`、`flac`、`m4a`、`ogg`、`wav`、`aac`）及其同名 `.lrc` 状态；不列出非音频文件/目录项，忽略零字节文件与 `.part`。按 `folder`、`filename` 不区分大小写稳定排序。`out_dir` 不存在或为空时返回空列表（仍为 200）。

成功响应：

```json
{
  "ok": true,
  "count": 1,
  "tracks": [
    {
      "id": "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3",
      "path": "叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3",
      "cover": "/api/cover?path=%E5%8F%B6%E6%83%A0%E7%BE%8E%20-%20%E5%91%A8%E6%9D%B0%E4%BC%A6%2F03%20%E6%99%B4%E5%A4%A9%20-%20%E5%91%A8%E6%9D%B0%E4%BC%A6.mp3",
      "filename": "03 晴天 - 周杰伦.mp3",
      "folder": "叶惠美 - 周杰伦",
      "title": "晴天",
      "artist": "周杰伦",
      "album": "叶惠美 - 周杰伦",
      "ext": "mp3",
      "size": 4317292,
      "mtime": 1798100000,
      "has_lyric": true,
      "lyric_path": "叶惠美 - 周杰伦/03 晴天 - 周杰伦.lrc"
    }
  ]
}
```

- `id` 同 `path`；`path` 为相对 `out_dir` 的 `/` 分隔路径；`folder` 为相对目录（根目录文件为 `""`）；`album` 为所在文件夹名（根目录文件为 `本地曲库`）。
- `title`/`artist` 从文件名解析：去掉开头曲目序号（如 `03 `），按最后一个 ` - ` 拆分 `歌名 - 歌手`；无法拆分时 `title` 为文件名主干、`artist` 为 `""`。
- `ext` 为小写扩展名；`size` 为字节数；`mtime` 为修改时间戳（秒）。
- `has_lyric` 为布尔值；`lyric_path` 在同名 `.lrc` 存在时为相对路径，否则为 `null`。
- `cover`（1.0.0-beta.2 增量）为封面 URL（`/api/cover?path=<urlencoded 相对路径>`），可直接用于 `<img src>`；无封面时该 URL 返回 404（前端回退 ♪）。
- 该端点递归扫描 `out_dir`（含子文件夹），但只返回音频文件，不列出非音频文件/目录项，不返回 `out_dir` 之外的任何路径或绝对路径。

### 3.3 `GET /api/audio?path=<相对路径>`（支持 `HEAD`）

流式返回 `out_dir` 内已存在的音频文件。`HEAD` 返回与 GET 相同的响应头、无响应体。

| 情形 | 状态码 | 关键响应头 / 行为 |
|---|---|---|
| 无 `Range` | `200 OK` | `Accept-Ranges: bytes`、`Content-Length: <文件字节数>`、`Content-Type` 按扩展名，完整流式返回 |
| `Range: bytes=start-end` | `206 Partial Content` | `Content-Range: bytes start-end/total`、`Content-Length: end-start+1`、`Accept-Ranges: bytes`，按字节精确返回 |
| `Range: bytes=start-` | `206 Partial Content` | 从 `start` 到文件末尾；`Content-Range: bytes start-(total-1)/total` |
| `Range: bytes=-suffix` | `206 Partial Content` | 返回末尾 `suffix` 字节；`Content-Range` 按实际区间 |
| 范围无效 / 越界 / 多段 Range | `416 Range Not Satisfiable` | 空响应体（`Content-Length: 0`）+ `Content-Range: bytes */total` + `Accept-Ranges: bytes` |
| 文件不存在 / 不是普通文件 / 0 字节音频 | `404 Not Found` | JSON `{"ok":false,"error":"..."}` |
| 非法路径 / 不支持的扩展名 | `400 Bad Request` | JSON `{"ok":false,"error":"..."}` |

`Content-Type` 映射：

| 扩展名 | `Content-Type` |
|---|---|
| `mp3` | `audio/mpeg` |
| `flac` | `audio/flac` |
| `m4a` | `audio/mp4` |
| `ogg` | `audio/ogg` |
| `wav` | `audio/wav` |
| `aac` | `audio/aac` |

其他约定：

- 服务端按块流式发送，不把大文件整体读入内存；客户端中断时安静结束。
- 只读取文件，不修改文件、不创建下载任务、不触发新下载。
- 路径安全见 3.1；`path` 必须相对 `out_dir`，**不要传 `E:\...` 绝对路径**。
- Range 只支持单段字节范围；多段 Range 返回 `416`。

### 3.4 `GET /api/lyric?path=<相对路径>`（本地歌词分支）

读取音频的同名 `.lrc` 歌词。`path` 可传**音频相对路径**（如 `叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3`）或对应 **`.lrc` 路径**，服务端内部解析为同主名 `.lrc`；路径安全规则同 3.1。无 `rid` 参数时走本分支；带 `rid` 时走 4.2 在线分支（同时传 `rid` 与 `path` 时优先 `rid`）。

- 同名 `.lrc` 存在：**HTTP 200**，`Content-Type: text/plain; charset=utf-8`，UTF-8 文本（去掉 BOM）。
- 不存在：**HTTP 200**，空响应体（`Content-Length: 0`），不返回 404。
- 非法路径或非音频/`.lrc` 扩展名：**HTTP 400**，JSON 错误。
- 单个 `.lrc` 超过 4 MiB 时返回 **HTTP 400**（歌词文件过大），避免异常大文件拖垮服务。
- 只返回对应同名 `.lrc` 的文本，不返回其他目录/其他文件的文本。

> `/api/agent/guide` 的播放器信息（`player` 对象）已在 v1.3.0 增加在线试听字段，完整示例见 4.3。

### 3.5 `GET /api/cover?path=<相对路径>` / `GET /api/cover?rid=<rid>&name=<歌名>&artist=<歌手>`（支持 `HEAD`）

1.0.0-beta.2 增量：本地曲库 / 播放列表的专辑封面。成功返回图片字节（`Content-Type: image/jpeg|png|gif|webp`，`Cache-Control: private, max-age=3600`）。

- `path` 分支（本地音频，必须为 `out_dir` 内相对音频路径，路径安全同 3.1）：解析顺序＝同目录 sidecar 图片（`cover/folder/front/album/封面` 或 `<stem>` 的 `.jpg/.jpeg/.png/.webp`）→ 音频内嵌封面（ID3v2 APIC、FLAC PICTURE、MP4 `covr`）→ 用文件名解析出的 `歌名/歌手` 经 `kuwo.search_music` 找封面并下载缓存。
- `rid` 分支（在线 / 播放列表条目）：`name`/`artist` 可随请求传入；不传时服务端从播放列表条目或最近任务按 rid 找元数据；优先精确 rid 命中，其次标题+歌手匹配。
- 远程兜底只允许下载 `kuwo.cn` / `*.kuwo.cn` 域名的图片，图片字节校验魔数且 ≤8 MiB；结果缓存到 `desktop/cover_cache/`（运行期数据，不入库、不进安装包）。
- 无封面 → `404` JSON `{"ok":false,"error":"暂无封面"}`；缺 `path`/`rid`/`name` → `400`；非法路径 / 非音频扩展名 → `400`；不会 500。
- 只读：不修改音频/歌词/播放列表，不创建 Job；无 `out_dir` 绝对路径回传。

## 4. 在线试听 API（v1.3.0，只读流）

v1.3.0 新增在线试听：前端在单曲 / 专辑详情 / 歌词搜索结果行内「试听」，经本机后端代理上游音频流并读取在线 LRC。**在线试听不写 `out_dir`、不缓存音频文件、不创建 Job、不改变 `/api/jobs`、不暴露上游直链**；试听面板的「下载此曲」是显式用户动作（走现有 `POST /api/job` 单曲下载入口），与试听/下载队列解耦。

### 4.1 `GET|HEAD /api/stream?rid=<rid>&quality=<quality>`

在线试听代理。`rid` 必填（非空字符串）；`quality` 默认 `mp3_128`，仅允许 `mp3_128`、`mp3_320`、`flac`（其他值 400）。后端调用 `kuwo.resolve_track_url(rid, quality)` 解析目标（内部复用音质候选与直链解析；`bitrate < 16` 占位音频被拒绝），再以 `User-Agent` 请求上游并流式转发；**响应中不出现上游直链**。

| 情形 | 状态码 | 关键响应头 / 行为 |
|---|---|---|
| 无 `Range` | `200 OK` | `Content-Type: audio/mpeg` 或 `audio/flac`（按实际格式）；`Accept-Ranges: bytes`；上游提供时带 `Content-Length`；流式转发完整音频 |
| `Range: bytes=start-end` / `bytes=start-` / `bytes=-suffix` | `206 Partial Content` | `Content-Range: bytes start-end/total`、`Content-Length: end-start+1`、`Accept-Ranges: bytes`；转发上游 206 分段 |
| 上游忽略 Range 返回 200 | `206 Partial Content` | 后端按上游 `Content-Length` 计算总长并自行跳过/截断为请求区间（上游未提供 `Content-Length` → 502 JSON） |
| 上游返回 416 / 越界 / 无效 / 多段 Range | `416 Range Not Satisfiable` | 空响应体（`Content-Length: 0`）+ `Content-Range: bytes */total`（能确定总长时）+ `Accept-Ranges: bytes` |
| `HEAD`（无 Range） | `200 OK` | 与无 Range GET 相同的头（`Content-Type`、`Accept-Ranges`、`Content-Length` 总长），无响应体 |
| 缺 `rid` / `rid` 为空 | `400 Bad Request` | JSON `{"ok":false,"error":"缺少 rid"}` |
| `quality` 非法 | `400 Bad Request` | JSON `{"ok":false,"error":"quality 仅支持 mp3_128、mp3_320 或 flac"}` |
| 解析失败 / 上游连接失败 / 上游非 200/206/416 | `502 Bad Gateway` | JSON `{"ok":false,"error":"..."}`（如「无法解析试听地址（可能无版权或需付费）」「在线试听上游连接失败」「在线试听上游返回 HTTP ...」）；不包含上游直链或内部堆栈 |

其他约定：

- `Content-Type` 按解析出的实际格式归一化为 `audio/mpeg`（mp3）或 `audio/flac`（flac）；不接受 `quality=auto`（前端 `auto` 映射为 `mp3_128`）。
- 单段 Range 语法同 `/api/audio`（`bytes=start-end`、`bytes=start-`、`bytes=-suffix`）；多段 Range 不支持（按实现返回 416；上游明确返回 416 时透传）。
- 上游请求带超时（约 25 秒）；`finally` 关闭上游连接。客户端切歌/拖动/关闭导致中断时，服务端安静结束并关闭上游连接，不留半开连接、临时文件或 Job。
- **只读副作用**：不写 `out_dir`、不缓存音频文件、不创建 Job、不改变 `/api/jobs`。
- 错误（在发送音频头之前）均为 JSON 非 2xx；一旦已开始发送音频流后上游中断，服务端记录日志并结束响应（不再改写为 JSON）。

### 4.2 `GET /api/lyric?rid=<rid>`

在线歌词：存在 `rid` 参数时走在线分支，调用 `kuwo.get_lyric(rid)` 返回带时间戳的 LRC 文本。

- 成功：**HTTP 200**，`Content-Type: text/plain; charset=utf-8`，UTF-8 LRC 文本。
- 无歌词：**HTTP 200** 空响应体（`Content-Length: 0`）。
- `rid` 为空：**HTTP 400** JSON `{"ok":false,"error":"缺少 rid"}`。
- 上游失败：**HTTP 502** JSON（错误信息简短，不包含上游直链/堆栈）。
- 同时传 `rid` 与 `path` 时优先 `rid`（`rid` 存在即走在线分支；空 `rid` 返回 400）；无 `rid` 时保持 v1.2 的 `?path=` 本地分支（3.4）。

### 4.3 `/api/agent/guide` 的播放器信息

v1.3.0 起 `/api/agent/guide` 返回 `{"ok": true, "guide": {...}}`：`guide.version` 为 `1.3.0`；`guide.capabilities` 第 5 项更新为「本地播放 + 在线试听（不落盘不建 Job）」；`guide.endpoints` 增加 `GET /api/library`、`GET /api/audio?path=<相对路径>`、`GET /api/lyric?path=<相对路径>`、`GET /api/stream?rid=<rid>&quality=mp3_128`、`GET /api/lyric?rid=<rid>`；`guide.player` 例如：

```json
{
  "player": {
    "engine": "native",
    "library": "/api/library",
    "audio": "/api/audio?path=<相对路径>",
    "lyric": "/api/lyric?path=<相对路径>",
    "stream": "/api/stream?rid=<rid>&quality=mp3_128",
    "online_lyric": "/api/lyric?rid=<rid>",
    "online_qualities": ["mp3_128", "mp3_320", "flac"],
    "formats": ["mp3", "flac", "m4a", "ogg", "wav", "aac"],
    "range": "bytes=start-end / bytes=start- / bytes=-suffix → 206 Partial Content",
    "note": "本地 /api/audio 仅允许 out_dir 内相对路径；/api/stream 由后端代理上游音频，不暴露直链、不落盘、不创建 Job；不做下载完成自动入队"
  }
}
```

实际返回以服务端为准；`guide.mcp_tools` 为 18 个（1.0.0-beta.2 新增 8 个播放列表工具）；1.0.0-beta.2 的 `guide` 还新增 `playlists` 对象（`endpoints`、`max_playlists:50`、`max_items:500`、`states:["downloaded","downloading","pending","missing"]`），`assistant.sse_events` 追加 `"confirm"`、`assistant.tools` 追加 8 个播放列表工具。

## 5. AI 助手 API（v1.4.0）

v1.4.0 在界面顶栏新增「AI 助手」对话框：用户自备 OpenAI 兼容 API（Base URL / API Key / 模型），后端以 OpenAI 兼容的 `POST {base_url}/chat/completions`（`stream:true` + `tools`）跑工具循环，把过程按契约 §3 通过 SSE 推给前端。聊天 UI 移植本地 vendored **deep-chat v2.5.1（MIT）**（`desktop/web/vendor/deep-chat/deepChat.bundle.js`），通过 `connect = {stream:true, handler}` 适配器消费本节的 SSE（**不是** `EventSource`，因为需要 POST + 自定义 body）。**1.0.0-beta.2 起新增 8 个播放列表工具（6 → 14）与 SSE 第 7 类事件 `confirm` + `POST /api/assistant/confirm`；MCP 18 个工具（新增 8 个）、CLI 新增 `playlist-*` 子命令**。

### 5.0 脱敏与安全红线

- `api_key` **只保存在本机 `desktop/config.json` 的 `assistant.api_key`**；默认配置中 `base_url`/`api_key`/`model` 全为空，不预填任何厂商或真实地址。
- `api_key` **永不**出现在任何 HTTP 响应体、SSE 事件、`/api/agent/guide`、日志、错误消息或 `tool_call.args` 中；前端只能看到 `has_key: true/false`。
- `GET/POST /api/config` 只返回/更新 `out_dir`、`port`、`default_quality`，**不返回 assistant 配置**。
- `error.message` ≤ 120 字，已脱敏：替换 key、去除 URL 的 query/整体 URL、去除本机绝对路径与堆栈；`tool_result.summary` ≤ 60 字，`tool_result.error` ≤ 120 字；**不下发完整结果集**。
- 前端不启用 deep-chat 的 `directConnection`/`webModel`/`demo`，页面不直连模型，不访问 CDN。

### 5.1 配置：`GET /api/assistant/config` 与 `POST /api/assistant/config`

`GET` 响应：

```json
{"ok": true, "configured": true, "base_url": "https://api.example.com/v1", "model": "example-model", "has_key": true}
```

`configured = base_url && model && has_key`。**响应不含 api_key**。

`POST` 请求体（所有字段可选）：

```json
{"base_url": "https://api.example.com/v1", "api_key": "<留空保持不变>", "model": "example-model", "clear_key": false}
```

| 字段 | 规则 |
|---|---|
| `base_url` | 必须是 `http`/`https` URL（去末尾 `/`）；`file:`/`javascript:`/`ftp:` 等 → **400** `{ok:false,error}`；省略保留原值 |
| `api_key` | 省略或空串/纯空白 → **保留原 key**；非空 → `strip()` 后更新；`clear_key:true` → 清空（优先于 `api_key`） |
| `model` | 字符串（去首尾空白，≤200 字）；省略保留原值 |
| `timeout_s` / `max_tool_rounds` | 可选整数（1–600 / 1–20） |
| `clear_key` | `true` 清空已保存 key |

成功：**200**，返回结构与 GET 相同（`{ok, configured, base_url, model, has_key}`）。校验失败：**400** `{ok:false,error}`（错误信息不含 key）。保存只改 `config.json` 的 `assistant` 子对象，`out_dir`/`port` 及其他顶层键原样保留。老配置缺 `assistant` 时按空默认值处理。

`config.json` 结构示例（**不含真实 key 的样例**）：

```json
{
  "out_dir": "E:\\Music\\InfinityMusicDownloader",
  "port": 8766,
  "assistant": {"base_url": "", "api_key": "", "model": "", "timeout_s": 90, "max_tool_rounds": 6}
}
```

### 5.2 模型列表：`POST /api/assistant/models`（可选）

请求体 `{}`，使用已保存配置向 `GET {base_url}/models`（`Authorization: Bearer <key>`）拉取；`base_url` 已以 `/v1` 结尾时不重复拼 `/v1`。只透传白名单字段：

```json
{"ok": true, "models": [{"id": "example-model", "owned_by": "example", "tool_call": true}]}
```

失败（未配置/网络/上游 4xx/5xx/格式无法解析）→ **502** `{"ok":false,"code":"...","error":"..."}`（脱敏，不含 key）；不返回 key、不改配置。

### 5.3 重置会话：`POST /api/assistant/reset`

请求体 `{"id": "<会话id>"}` → `{"ok": true}`。清空该会话的服务端内存历史；`id` 不存在或非法也返回 `{ok:true}`（不报错）。会话历史为进程内 `dict`（不落盘），服务重启即丢。

### 5.4 对话：`POST /api/assistant/chat`（SSE）

请求体 `{"id": "<会话id>", "message": "<用户输入>"}`。前置校验失败走**普通 JSON**（不是 SSE）：

| 情形 | 状态码 | 响应体 |
|---|---|---|
| 未配置（缺 base_url / api_key / model） | 400 | `{"ok":false,"code":"NOT_CONFIGURED","error":"请先在设置中填写 API 地址、API Key 与模型"}` |
| `message` 为空或去空白后为空 | 400 | `{"ok":false,"error":"消息不能为空"}` |
| `message` 去空白后 > 4000 字 | 400 | `{"ok":false,"error":"消息过长（最多 4000 字）"}` |
| body > 64KB | 400 | `{"ok":false,"error":"请求体过大"}` |
| `id` 缺失或非法（仅 `[A-Za-z0-9_-]{1,64}`） | 400 | `{"ok":false,"error":"会话 id 非法（...）"}` |
| 同 `id` 并发第二条请求 | 409 | `{"ok":false,"code":"BUSY","error":"上一条还在回复中"}` |

成功响应头：`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`、`X-Accel-Buffering: no`、`Connection: close`；采用 `Connection: close` + 流式写完关闭连接（不是 `Content-Length`），每帧写完立即 flush。每帧格式 `data: <JSON>\n\n`；JSON 顶层固定 `type` + `seq`（流内从 1 递增）。

| type | 字段 | 说明 |
|---|---|---|
| `delta` | `text` | 助手正文增量（已剥离情绪标签）；首帧 `delta` 即「开口」 |
| `tool_call` | `id`, `name`, `args`(object) | 开始执行一次工具（上游把该 tool_call 的 name/arguments 收全后发一条）；`args` 已脱敏 |
| `tool_result` | `id`, `name`, `ok`, `summary?`, `error?`, `count?`, `cancelled?`, `timed_out?` | 工具返回；`summary` ≤ 60 字、`error` ≤ 120 字；不下发完整结果集。1.0.0-beta.2 起需确认工具被拒/超时时 `ok:false, cancelled:true`（超时另带 `timed_out:true`） |
| `emotion` | `cue`, `intensity?` | 可选；`cue` ∈ 9 个枚举（`idle/listening/thinking/searching/working/happy/surprised/error/shy`），越界丢弃 |
| `done` | `finish` | `finish` ∈ `ok`（另有 `stopped`/`error` 保留语义）；回合结束，**必关流** |
| `error` | `code`, `message`（≤ 120 字） | 不可恢复错误，**发完即关流**（不再发 `done`）；message 不含 key、堆栈、上游 URL 的 query、本机绝对路径 |
| `confirm` | `confirm_id`, `tool`, `action`, `summary`, `count`, `items?`, `ttl_ms` | **1.0.0-beta.2 新增第 7 类事件**：需确认工具**执行之前**发出并挂起等待 `POST /api/assistant/confirm`。`confirm_id` = `cf_` + 8 位十六进制 token；`action` ∈ `delete_playlist` \| `clear_playlist` \| `remove_from_playlist` \| `download_playlist`；`summary` ≤ 120 字；`count` 受影响条目数 int；`items` 可选 ≤ 5 个名称；`ttl_ms` 60000；`seq` 照常自增 |

`error.code` 取值：`AUTH`（上游 401/403，message「API Key 无效或无权限」）、`RATE_LIMIT`（429）、`UPSTREAM`（网络/上游 4xx 如模型不支持 tools/上游 5xx，message 只保留上游 `error.message` 前 100 字并脱敏）、`TIMEOUT`（连接/读取超时）、`TOO_MANY_ROUNDS`（工具调用超过 `max_tool_rounds`，默认 6 轮）。

**`confirm` 事件与 `POST /api/assistant/confirm`（1.0.0-beta.2）**：需确认工具（`remove_from_playlist` / `delete_playlist` / `download_playlist`）在**执行之前**发 `confirm` 并挂起（最多 60 秒，`ASSISTANT_CONFIRM_TIMEOUT`）等用户确认；`confirm` 不写进会话历史，`summary`/`items` 不含 key、不含绝对路径。批准 → 才发 `tool_call{id,name,args}` → 执行 → `tool_result` → 继续下一轮；拒绝 → **不发 `tool_call`**，发 `tool_result{id,name,ok:false,cancelled:true,error:"用户已取消"}`；超时 → 同 `tool_result{ok:false,cancelled:true,timed_out:true,error:"确认超时，已取消"}`；客户端断开 → 清挂起记录直接返回。`/api/assistant/reset` 若有挂起确认 → 按拒绝唤醒并注销。同一回合多个需确认调用依序各自确认（不合并）。详见 §7。

#### 工具（14 个，名字固定）

| 工具 | 参数（JSON Schema） | 执行 | `tool_result.summary` 示例 |
|---|---|---|---|
| `search_music` | `{keyword:string, page?:int=1, size?:int=12(1..20)}` | `kuwo.search_music(keyword, page, size)`（字段同 `/api/search/song`） | 「找到 N 首」；`count=N` |
| `search_album` | `{keyword:string, page?:int=1, size?:int=12(1..20)}` | `kuwo.search_album`（同 `/api/search/album`） | 「找到 N 张专辑」；`count=N` |
| `search_lyric` | `{q:string, limit?:int=10(1..20)}` | `kuwo.search_lyric`（同 `/api/search/lyric`） | 「匹配 N 首」；`count=N` |
| `download_song` | `{rid:string, name?:string, artist?:string}` | 与 `POST /api/job` `kind:"song"` 同一创建逻辑（`quality:"auto"`, `lyric:true`, `overwrite:false`） | 「已创建下载任务：<歌名>」；`count=1` |
| `download_album` | `{albumid:string, name?:string, artist?:string, rids?:string[]}` | `kuwo.get_album(albumid)` 取 `album + tracks`；给了 `rids` 只保留这些（必须 ∈ tracks）；`kind:"album"` 同一创建逻辑；**单次最多 20 首**，超过返回失败让模型请用户确认后分批 | 「已创建专辑任务：<专辑名>（N 首）」 |
| `get_job_status` | `{id?:string}` | 无 `id` → 最近 12 条任务摘要；有 `id` → 等价 `/api/job?id=` | 「任务进行中 3/10」或「队列空闲」 |
| `list_playlists` | `{}` | 等价 `GET /api/playlists` 摘要（每列表 `id,name,count,downloaded,pending`） | 「共 N 个播放列表」 |
| `get_playlist` | `{id?:string, name?:string}` | `id` 直取；只给 `name` 时精确匹配，0 个或多个同名 → `ok:false` 并列出候选（`id,name,count`）让模型追问；返回 `id` 与**前 30 条**（`key,rid,name,artist,state`）+ 各状态计数 | 「《深夜》33 首，已下载 5」 |
| `create_playlist` | `{name:string, items?:[{rid,name?,artist?,album?,duration?,has_lossless?}]}` | 创建（可同时带 items，走与 `/api/playlists` + `/api/playlist/add` 同一套校验）；返回新 `id` 与摘要 | 「已创建播放列表《深夜》」 |
| `add_to_playlist` | `{playlist_id?:string, name?:string, items:[{rid,name?,artist?,album?,duration?,has_lossless?}]}` | `playlist_id` 优先，否则按 `name` 唯一匹配（不唯一 → `ok:false`）；items 1–50 条，按 key 去重；返回 `added / skipped` | 「已加入 3 首（跳过 1 首）」 |
| `remove_from_playlist` | `{id:string, keys?:string[], all?:boolean}` | 移除指定 key（按 key 或 rid 都接受：先按 key 精确，再按 rid 匹配）或 `all:true` 清空（**清空不是删列表**）；`keys` 与 `all` 至少给一个；`all:true` 时 action 记 `clear_playlist`。**需确认** | 「已移出 2 首」 |
| `rename_playlist` | `{id:string, name:string}` | 改名 | 「已改名《深夜》」 |
| `delete_playlist` | `{id:string}` | 删除列表（不删文件）。**需确认** | 「已删除播放列表《深夜》」 |
| `download_playlist` | `{id:string}` | 等价 `POST /api/playlist/download` 的内部函数（整列表 1 个 `kind:"songs"` Job；**确认后不限 20 首**；无待下载 → `ok:false`；BUSY → `ok:false`「已有下载任务在跑，请等待完成或取消后再试」）。**需确认** | 「已创建播放列表下载任务（N 首）」 |

工具回传给模型的结果已裁剪（搜索类最多 Top 8；每首只留 `rid,name,artist,album,duration,has_lossless`；专辑只留 `albumid,name,artist,releaseDate,trackCount`；整个 `content` ≤ 3500 字；job 类只留 `id,kind,title,status,done,skipped,failed,total,progress`）。搜索 0 结果仍返回 `ok:true, count:0`。创建任务遇 BUSY 返回 `{ok:false,error:"已有下载任务在跑，请等待完成或取消后再试"}`。工具执行**直接调用 server 内已有函数**，不子进程、不 `urllib` 回环请求自己端口，流式期间不持 `JOBS_LOCK` 或配置锁。

#### 会话历史与情绪标签

- 会话历史：进程内 `dict[id -> messages]` 加锁；每会话保留最近 ≤ 40 条且总字符 ≤ ~60k（超了从最早的 user 开始丢，保留 system）；空闲 TTL 30 分钟；会话数上限 32（LRU 淘汰）；`/api/assistant/reset` 清空；服务重启丢历史可接受。
- 系统提示词内置中文：身份为「无限音乐下载器」的 AI 助手；通过 14 个工具操作（1.0.0-beta.2 起，原 6 个 + 8 个播放列表工具）；不编造歌名/歌手/rid/下载结果/任务状态；下载前需用户明确表达下载意图；单次最多 20 首；整张专辑需用户明确说「整张/全部」；创建任务后查一次 `get_job_status` 并如实汇报；BUSY 如实告知；回复简洁中文、默认 ≤ 120 字；可选用 `<mood>happy|shy|surprised|thinking</mood>` 表达情绪。1.0.0-beta.2 起还要求：需确认工具返回 `cancelled` 表示用户取消或超时，如实告知并停止该动作，不要重试；删列表/清空/移除不删本地文件。
- 情绪标签剥离：后端逐字符状态机缓冲（遇到 `<` 开始可疑缓存，确认是 `<mood>`/`</mood>` 吃掉并转 `emotion`，否则原样吐出），保证 `delta` 文本永远不出现 `<mood` / `</mood>`；值不在 9 cue 白名单直接丢弃（不产生 `emotion` 事件）。
- 上游兼容：正常 SSE（`data: {...}` 行、`data: [DONE]` 结束，`data:` 后无空格也容错）**以及**忽略 `stream` 直接返回整段 JSON 的非流式上游（解析成等价的 delta + tool_calls，工具调用同样可循环）。
- 客户端断开（abort）：捕获 `BrokenPipeError`/`ConnectionAbortedError`/`ConnectionResetError`，立刻停上游读数、释放会话占用、静默结束线程，不刷 error 日志。

#### curl 示例

```bash
BASE=http://127.0.0.1:8766   # 实际端口以 `python imd.py ping --json` 为准

# 读取配置状态（不含 key）
curl -s "$BASE/api/assistant/config"

# 保存配置（api_key 省略/空串保留原值；示例 key 为假值）
curl -s -X POST "$BASE/api/assistant/config" -H "Content-Type: application/json" \
  -d '{"base_url":"https://api.example.com/v1","api_key":"sk-test","model":"example-model"}'

# 拉取模型列表（可选）
curl -s -X POST "$BASE/api/assistant/models" -H "Content-Type: application/json" -d '{}'

# 发送一条消息并查看 SSE 帧（-N 关闭缓冲）
curl -sN -X POST "$BASE/api/assistant/chat" -H "Content-Type: application/json" \
  -d '{"id":"conv-1","message":"帮我搜一下周杰伦的晴天"}'

# 重置会话
curl -s -X POST "$BASE/api/assistant/reset" -H "Content-Type: application/json" -d '{"id":"conv-1"}'
```

#### fetch 示例（前端 handler 适配器消费 SSE；不能用 `EventSource`）

```js
// 前端 deep-chat connect.handler 适配器核心（简化；完整版见 desktop/web/index.html）：
async function chat(message) {
  const res = await fetch('/api/assistant/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: 'conv-1', message }),   // EventSource 只能 GET，故必须用 fetch + POST
    signal: ac.signal,
  });
  if (!res.ok || !(res.headers.get('content-type') || '').includes('text/event-stream')) {
    const j = await res.json().catch(() => ({})); throw new Error(j.error || ('HTTP ' + res.status));
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder('utf-8');
  let buf = '';
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const data = frame.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trimStart()).join('\n');
      if (!data) continue;
      const evt = JSON.parse(data);
      if (evt.type === 'delta') onDelta(evt.text);            // 逐段喂给 deep-chat: signals.onResponse({ text })
      else if (evt.type === 'tool_call') onToolCall(evt);     // 工具活动条 + mascot cue
      else if (evt.type === 'tool_result') onToolResult(evt);
      else if (evt.type === 'emotion') onEmotion(evt.cue);    // 白名单外由 mascot bus 丢弃
      else if (evt.type === 'done') onDone(evt.finish);
      else if (evt.type === 'error') onError(evt.message);
    }
  }
}
```

> 前端 deep-chat handler 内 `delta` 逐段调用 `signals.onResponse({ text })` 流式追加；`tool_call`/`tool_result` 不进聊天流，只更新聊天区上方工具活动条和看板娘 cue；`error` 先 `await signals.onResponse({ text: ' ' })` 占位再 `await signals.onResponse({ error })`（deep-chat 2.5.1 的流式错误路径要求已有流式消息），错误气泡由 deep-chat 自带样式渲染，占位气泡由 `auxiliaryStyle` 隐藏。

### 5.5 `/api/agent/guide` 的 `assistant` 对象

`guide.version` 恒等于服务 `APP_VERSION`（当前为 `1.0.0`）；v1.4.0 起 `guide.endpoints` 追加 `/api/assistant/config`（GET/POST）、`/api/assistant/chat`（POST SSE）、`/api/assistant/reset`（POST）、`/api/assistant/models`（POST）；`guide.capabilities` 追加第 6 条「AI 对话框（内部迭代 v1.4.0 起）：界面内置对话面板（vendored deep-chat），用户自备 OpenAI 兼容 API，通过工具调用（search_music / search_album / search_lyric / download_song / download_album / get_job_status）完成搜索、下载与任务查询；API Key 只存本机 config.json、永不下发前端」；新增 `guide.assistant`：

```json
{
  "assistant": {
    "engine": "deep-chat",
    "deep_chat_version": "2.5.1",
    "config": "/api/assistant/config",
    "chat": "/api/assistant/chat",
    "reset": "/api/assistant/reset",
    "models": "/api/assistant/models",
    "sse_events": ["delta", "tool_call", "tool_result", "emotion", "done", "error", "confirm"],
    "tools": [
      {"name": "search_music", "args": ["keyword", "page?", "size?"], "desc": "搜索单曲"},
      {"name": "search_album", "args": ["keyword", "page?", "size?"], "desc": "搜索专辑"},
      {"name": "search_lyric", "args": ["q", "limit?"], "desc": "按歌词搜歌名"},
      {"name": "download_song", "args": ["rid", "name?", "artist?"], "desc": "创建单曲下载任务"},
      {"name": "download_album", "args": ["albumid", "name?", "artist?", "rids?"], "desc": "创建专辑下载任务（单次最多 20 首）"},
      {"name": "get_job_status", "args": ["id?"], "desc": "查询任务状态/最近任务"},
      {"name": "list_playlists", "args": [], "desc": "列出播放列表（摘要）"},
      {"name": "get_playlist", "args": ["id?", "name?"], "desc": "查看播放列表详情（前 30 条）"},
      {"name": "create_playlist", "args": ["name", "items?"], "desc": "创建播放列表"},
      {"name": "add_to_playlist", "args": ["playlist_id?", "name?", "items"], "desc": "向播放列表加歌"},
      {"name": "remove_from_playlist", "args": ["id", "keys?", "all?"], "desc": "移除/清空播放列表条目（需确认）"},
      {"name": "rename_playlist", "args": ["id", "name"], "desc": "重命名播放列表"},
      {"name": "delete_playlist", "args": ["id"], "desc": "删除播放列表（需确认；不删文件）"},
      {"name": "download_playlist", "args": ["id"], "desc": "整列表批量下载（需确认；1 个 songs Job）"}
    ],
    "api_key_note": "API Key 只保存在本机 config.json，永不下发给前端、日志或工具参数；请通过设置面板或 POST /api/assistant/config 写入"
  }
}
```

`guide.assistant` 不含任何示例 key 或真实地址；`guide.mcp_tools` 为 18 个（1.0.0-beta.2 新增 8 个播放列表工具）。1.0.0-beta.2 起 `guide.endpoints` 追加 `/api/playlist*` 与 `/api/assistant/confirm`；`guide.capabilities` 追加一条「播放列表（1.0.0-beta.2）：…」；新增 `guide.playlists` 对象：`{"endpoints": [...], "max_playlists": 50, "max_items": 500, "states": ["downloaded", "downloading", "pending", "missing"]}`；`guide.assistant.sse_events` 追加 `"confirm"`，`guide.assistant.tools` 追加上述 8 个播放列表工具。

## 6. 播放列表 API（v1.0.0-beta.2）

v1.0.0-beta.2 新增「播放列表」：服务端持久化的命名歌单（**混合型**——已下载本地曲目与还没下载的在线曲目共用一个列表）。数据存 `desktop/playlists.json`（`APP_DIR`，与 `config.json` 同目录；**运行期数据，不入库、不随仓库**）；界面、HTTP、MCP、CLI、AI 助手共用同一份数据。所有接口只返回相对 `out_dir` 的 `path`，绝不回传 `out_dir` 绝对路径或盘符。

### 6.1 数据模型

数据层：`desktop/playlists.py`（由 `server.py` import；`desktop/install.py` 的 `APP_FILES` 已含 `playlists.py`）。

`desktop/playlists.json`：

```json
{
  "version": 1,
  "playlists": [
    {
      "id": "pl_a1b2c3d4",
      "name": "深夜",
      "created_at": 1798190000,
      "updated_at": 1798190500,
      "sort": {"mode": "added", "dir": "asc"},
      "items": [
        {
          "rid": "1234567",
          "path": "深夜/01 晴天 - 周杰伦.mp3",
          "name": "晴天",
          "artist": "周杰伦",
          "album": "叶惠美",
          "duration": 269,
          "has_lossless": true,
          "added_at": 1798190100,
          "source": "search"
        }
      ]
    }
  ]
}
```

- 列表字段：`id`（`pl_` + 8 位小写十六进制）、`name`、`created_at`、`updated_at`（epoch 秒）、`sort`（`{mode,dir}`）、`items[]`。
- 条目字段：`key`（读详情时派生：有 `rid` 用 `rid`；无 `rid` 用 `local:<path>`）、`rid?`、`path?`（相对 `out_dir`、正斜杠）、`name`、`artist`、`album`、`duration`（int 秒）、`has_lossless`（bool/null）、`added_at`、`source`（`"search"` | `"library"` | `"assistant"`，缺省 `"search"`）。
- **去重主键**：有 `rid` → key=`rid`；无 `rid` → key=`local:<path>`；同一列表内 key 唯一；跨列表互不影响。
- **校验与上限**（都 400）：`name` `strip()` 后 1–40 字，含控制字符（`< 0x20`）→ 400；**允许重名**、**允许空列表**；列表 ≤ **50**（超限：`播放列表数量已达上限（50）`）；每列表 ≤ **500** 首（超限：`播放列表最多 500 首，当前 N 首，本次最多还能加 M 首`，整批拒绝）；`add` 一次 ≤ 500 条；`rid` 与 `path` 至少给一个（都给时以 `rid` 为 key、`path` 仅作补充）；本地 `path` 必须是**当前曲库扫描结果里的相对路径**（`/api/library` 的 path 集合），绝对路径/盘符/`..`/反斜杠 → 400；存储时统一 `\` → `/`、去首尾 `/`。
- **原子写与并发**：`PLAYLISTS_LOCK = threading.RLock()`，所有读改写都在锁内「读文件 → 改 → 写 `playlists.json.tmp` → `os.replace`」；文件缺失按 `{"version":1,"playlists":[]}`；JSON 损坏/结构不符 → 坏文件改名 `playlists.json.bad-<ts>` 后按空数据继续（不 500）；`updated_at` 每次修改刷新。

### 6.2 条目四态 `state`（读详情实时计算，不落盘）

按顺序判断，先命中先得：

1. **`downloading`**：`JOBS` 中存在活跃任务（`status in ("queued","running")`），其 items 有同 `rid` 且该 item 状态 ∈ `pending/resolving/downloading`。
2. **`downloaded`**：条目 `path` 非空，且 `path` ∈ 当前曲库（`_library_payload()` 的 path 集合）。
3. **`missing`**：条目 `path` 非空但不在曲库（文件被移走/删了）。
4. **`pending`**：其余（有 `rid` 但 `path` 为空，或既无 `path` 也无在跑任务）。

> 纯本地条目（无 rid、只有 path）只会是 `downloaded` 或 `missing`。每次进入任何播放列表读写接口前先执行 `_reconcile_playlist_items()`（幂等，只在有变化时落盘）：遍历 `JOBS` 全部任务，对 `status in ("done","skipped")` 且 `path` 非空、`rid` 非空的 item，`rel = os.path.relpath(item["path"], job.out_root)` → 正斜杠 → 回写所有同 `rid` 且（`path` 为空 或 `path == rel`）的条目；`_prune_jobs()` 之前也调用一次。取消/失败条目不写 `path`。

### 6.3 端点一览

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/api/playlists` | — | `{ok:true, count:N, playlists:[{id,name,count,downloaded,pending,downloading,missing,created_at,updated_at,sort:{mode,dir}}]}`（按 `created_at` 倒序；**不含 items**） |
| POST | `/api/playlists` | `{name}` | `{ok:true, playlist:{…摘要同上}}` |
| GET | `/api/playlist?id=<id>` | `id`（query） | `{ok:true, playlist:{id,name,created_at,updated_at,sort,count,downloaded,pending,downloading,missing,items:[{key,rid,path,name,artist,album,duration,has_lossless,state,added_at,source}]}}`；不存在 404 `{ok:false,error:"播放列表不存在"}` |
| POST | `/api/playlist/rename` | `{id, name}` | `{ok:true, playlist:{…摘要}}` |
| POST | `/api/playlist/delete` | `{id}` | `{ok:true}`（**不删任何本地文件**） |
| POST | `/api/playlist/add` | `{id, items:[{rid?, path?, name?, artist?, album?, duration?, has_lossless?, source?}]}` | `{ok:true, added:n, skipped:[{key, reason:"duplicate"}], playlist:{…摘要}}` |
| POST | `/api/playlist/remove` | `{id, keys:[...]}` | `{ok:true, removed:n, count:<剩余数>}`（不存在的 key 忽略） |
| POST | `/api/playlist/clear` | `{id}` | `{ok:true, removed:n}`（清空条目，列表与 sort 保留） |
| POST | `/api/playlist/sort` | `{id, mode:"added"\|"title"\|"artist"\|"manual", dir?:"asc"\|"desc"}` | `{ok:true, playlist:{…摘要}}` |
| POST | `/api/playlist/reorder` | `{id, keys:[...]}` | `{ok:true}`（`keys` 必须为当前全部条目 key 的一个排列，否则 400；`sort` 置 `{mode:"manual",dir:"asc"}`） |
| POST | `/api/playlist/download` | `{id}` | `{ok:true, job:{id,kind,title,status,total}, queued:n, skipped:{downloaded:a, downloading:b}}` |

**排序规则（`POST /api/playlist/sort`）**：`added` → 按 `(added_at, key)`；`title` → 按 `(name.casefold(), added_at, key)`；`artist` → 按 `(artist.casefold(), name.casefold(), added_at, key)`（空 artist 视为 `""` 排最前）；`dir="desc"` 取反；`manual` → 保持当前数组顺序只记 `sort`。**排序立即落到 `items` 数组顺序并落盘**。服务端按 casefold 码点字典序，不做拼音。

**`POST /api/playlist/add` 校验**：`id` 不存在 404；`items` 空或非数组 400；条目既无 `rid` 又无 `path` → 400；`path` 不在曲库 → 该条 400（若请求里既有合法又有非法：**整批拒绝**，消息说明第几条不合法）；超出 500 首 → 400。重复 key → `skipped:[{key, reason:"duplicate"}]`。

**`POST /api/playlist/download`（整列表 1 个任务）**：待下载集合 = `state == "pending"` 且 `rid` 非空的条目（按当前数组顺序）；`downloaded` / `downloading` / `missing` / 纯本地条目自动跳过并在 `skipped` 里回报数量。无待下载 → 400 `{ok:false,error:"没有待下载的曲目"}`；已有 `queued/running` 任务 → 409 `{ok:false,code:"BUSY",error:"已有下载任务进行中（<title>），请等待完成或先取消"}`。成功创建**恰好 1 个 Job**：`kind="songs"`、`collection/album={"name": playlist["name"], "artist":"", "albumid":"", "cover":""}`（文件夹=列表名，落盘 `out_dir/<列表名>/01 晴天 - 周杰伦.mp3`）、`tracks=[{rid,name,artist,duration,has_lossless,no:i+1}...]`、`quality="auto"`、`lyric=True`、`overwrite=False`；**不设 20 首上限**（列表上限 500）；`download_song`/`download_album` 的 20 首上限不变。点 `pending` 行是前端直接 `POST /api/job` `{kind:"song", song:{rid,name,artist}}`（同样 409 BUSY）。

**错误码**：400（名称/超限/条目无效/没有待下载/`reorder` 集合不一致等，`{ok:false,error}`）、404（列表不存在，`{ok:false,error:"播放列表不存在"}`）、409 `{ok:false,code:"BUSY",error:"已有下载任务进行中（<title>），请等待完成或先取消"}`。所有响应只出现相对路径，不出现 `out_dir` 绝对路径或盘符。

### 6.4 curl 示例

```bash
BASE=http://127.0.0.1:8766   # 实际端口以 `python imd.py ping --json` 为准

# 新建播放列表 → 记下 id
curl -s -X POST "$BASE/api/playlists" -H "Content-Type: application/json" -d '{"name":"深夜"}'

# 列表摘要 / 详情
curl -s "$BASE/api/playlists"
curl -s -G "$BASE/api/playlist" --data-urlencode "id=pl_a1b2c3d4"

# 加歌（在线 rid；本地条目用 path；示例 rid 为假值）
curl -s -X POST "$BASE/api/playlist/add" -H "Content-Type: application/json" --data-raw '{
  "id":"pl_a1b2c3d4",
  "items":[{"rid":"228908","name":"晴天","artist":"周杰伦","album":"叶惠美","duration":269,"has_lossless":true,"source":"search"}]
}'

# 排序 / 手动顺序
curl -s -X POST "$BASE/api/playlist/sort" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4","mode":"title","dir":"asc"}'
curl -s -X POST "$BASE/api/playlist/reorder" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4","keys":["228908"]}'

# 整列表批量下载 → 1 个 kind:songs Job；轮询 GET /api/job?id=
curl -s -X POST "$BASE/api/playlist/download" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4"}'

# 改名 / 移出 / 清空 / 删除（不删本地音频文件）
curl -s -X POST "$BASE/api/playlist/rename" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4","name":"深夜"}'
curl -s -X POST "$BASE/api/playlist/remove" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4","keys":["228908"]}'
curl -s -X POST "$BASE/api/playlist/clear" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4"}'
curl -s -X POST "$BASE/api/playlist/delete" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4"}'
```

## 7. AI 助手 `confirm` 确认事件（v1.0.0-beta.2）

v1.0.0-beta.2 在 `/api/assistant/chat` 的 SSE 新增第 7 类事件 `confirm`：当模型调用**需确认**的播放列表工具（`remove_from_playlist` / `delete_playlist` / `download_playlist`）时，后端在**执行之前**发 `confirm` 并挂起（最多 60 秒）等用户确认；用户确认后才会出现 `tool_call`。

| type | 字段 | 说明 |
|---|---|---|
| `confirm` | `confirm_id`, `tool`, `action`, `summary`, `count`, `items?`, `ttl_ms` | `confirm_id`=`cf_`+8 位十六进制 token；`tool`=工具名；`action` ∈ `delete_playlist` \| `clear_playlist` \| `remove_from_playlist` \| `download_playlist`；`summary` ≤120 字中文摘要；`count` 受影响条目数 int；`items?` ≤5 个名称；`ttl_ms`=60000；`seq` 照常自增 |

- **批准**：`POST /api/assistant/confirm {id, confirm_id, approve:true}` → 才发 `tool_call{id,name,args}` → 执行 → `tool_result` → 写 tool 历史 → 继续下一轮。
- **拒绝**：**不发 `tool_call`**；发 `tool_result{id, name, ok:false, cancelled:true, error:"用户已取消"}`；历史里写 `{"ok":false,"cancelled":true,"error":"用户已取消，操作未执行"}`；继续循环让模型用文字回应。
- **超时**（60 秒）：同上，`error:"确认超时，已取消"`，另带 `timed_out:true`。
- **客户端断开**：清挂起记录，直接返回（不再发任何帧）。
- 同一回合多个需确认调用依序各自确认（不合并）；`confirm` 不写进会话历史；`summary`/`items` 不含 key、不含绝对路径；`/api/assistant/reset` 有挂起确认 → 按拒绝唤醒并注销。**`tool_result.cancelled:true` 不算 error cue**（前端不 emit error、不弹错误气泡）。

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| POST | `/api/assistant/confirm` | `{id:"<会话id>", confirm_id:"cf_xxxxxxxx", approve:true\|false}` | `{ok:true, accepted:true}`；`confirm_id` 不存在/已过期/已应答，或 `id` 与登记会话不符 → 404 `{ok:false,error:"确认已失效或不存在"}`；`approve` 非布尔或字段缺失 → 400 |

```bash
BASE=http://127.0.0.1:8766
# 收到 SSE confirm 事件后（confirm_id 取自事件）：
curl -s -X POST "$BASE/api/assistant/confirm" -H "Content-Type: application/json" \
  -d '{"id":"conv-1","confirm_id":"cf_1a2b3c4d","approve":true}'
# 拒绝：approve:false → 无 tool_call，只有 tool_result{cancelled:true}
```

## curl 示例

```bash
BASE=http://127.0.0.1:8766   # 实际端口以 `python imd.py ping --json` 为准

# 探活
curl -s "$BASE/api/ping"

# 搜索单曲 / 专辑 / 按歌词搜歌名
curl -s -G "$BASE/api/search/song"  --data-urlencode "keyword=晴天" --data-urlencode "page=1" --data-urlencode "size=12"
curl -s -G "$BASE/api/search/album" --data-urlencode "keyword=叶惠美"
curl -s -G "$BASE/api/search/lyric" --data-urlencode "q=从前从前有个人爱你很久" --data-urlencode "limit=10"

# 专辑详情
curl -s -G "$BASE/api/album" --data-urlencode "id=1293"

# 创建单曲任务（kind=song）
curl -s -X POST "$BASE/api/job" -H "Content-Type: application/json" --data-raw '{
  "kind": "song",
  "song": {"rid": "228908", "name": "晴天", "artist": "周杰伦", "album": "叶惠美", "duration": 269, "has_lossless": true},
  "quality": "auto", "lyric": true, "overwrite": false
}'

# 创建多曲批量任务（kind=songs）
curl -s -X POST "$BASE/api/job" -H "Content-Type: application/json" --data-raw '{
  "kind": "songs",
  "collection": {"name": "单曲合集", "artist": ""},
  "tracks": [
    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": true},
    {"rid": "238210", "name": "以父之名", "artist": "周杰伦", "duration": 342, "has_lossless": true}
  ],
  "quality": "auto", "lyric": true, "overwrite": false
}'

# 创建专辑任务（kind=album；省略 kind 等价）
curl -s -X POST "$BASE/api/job" -H "Content-Type: application/json" --data-raw '{
  "kind": "album",
  "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦", "cover": ""},
  "tracks": [{"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": true, "no": 3}],
  "quality": "auto", "lyric": true, "overwrite": false
}'

# 查询任务（注意 id 是 query 参数）、查看最近任务、取消
curl -s "$BASE/api/job?id=<job_id>"
curl -s "$BASE/api/jobs"
curl -s -X POST "$BASE/api/job/cancel" -H "Content-Type: application/json" --data-raw '{"id":"<job_id>"}'

# 本地曲库（只读；只列出 out_dir 中已存在的非空音频及同名 .lrc 状态）
curl -s "$BASE/api/library"

# 本地音频：整首（200）；用 Range 取前 1024 字节（206）
# 用 -G + --data-urlencode 传相对路径（不要传 E:\... 绝对路径）
curl -s -G "$BASE/api/audio" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3" -o /dev/null -D -
curl -s -G "$BASE/api/audio" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3" \
  -H "Range: bytes=0-1023" -o /dev/null -D -

# 等价写法：相对路径已 URL 编码（/ 编码为 %2F，空格为 %20）
curl -s -H "Range: bytes=0-1023" \
  "$BASE/api/audio?path=%E5%8F%B6%E6%83%A0%E7%BE%8E%20-%20%E5%91%A8%E6%9D%B0%E4%BC%A6%2F03%20%E6%99%B4%E5%A4%A9%20-%20%E5%91%A8%E6%9D%B0%E4%BC%A6.mp3" \
  -o /dev/null -D -

# 越界 Range 应返回 416 + Content-Range: bytes */<total>
curl -s -G "$BASE/api/audio" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3" \
  -H "Range: bytes=999999999-" -o /dev/null -D -

# 仅取响应头（HEAD，无响应体）
curl -sI -G "$BASE/api/audio" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"

# 歌词：传音频相对路径或同名 .lrc 路径均可；无歌词时返回 200 空串
curl -s -G "$BASE/api/lyric" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.mp3"
curl -s -G "$BASE/api/lyric" --data-urlencode "path=叶惠美 - 周杰伦/03 晴天 - 周杰伦.lrc"

# 在线试听（v1.3.0；默认 mp3_128，可选 mp3_320 / flac；后端代理，不落盘、不建 Job、不暴露直链）
# 整首（200）；Range 取前 1024 字节（206）；HEAD 只取响应头
curl -s -G "$BASE/api/stream" --data-urlencode "rid=228908" -o /dev/null -D -
curl -s -G "$BASE/api/stream" --data-urlencode "rid=228908" --data-urlencode "quality=mp3_320" \
  -H "Range: bytes=0-1023" -o /dev/null -D -
curl -sI -G "$BASE/api/stream" --data-urlencode "rid=228908" --data-urlencode "quality=mp3_128"

# 在线歌词（200 UTF-8 LRC；无歌词 200 空串；缺 rid 400；上游失败 502 JSON）
curl -s -G "$BASE/api/lyric" --data-urlencode "rid=228908"

# 错误示例：缺 rid / 非法 quality → 400 JSON；上游失败 → 502 JSON（错误体不含上游直链）
curl -s -G "$BASE/api/stream" -D -
curl -s -G "$BASE/api/stream" --data-urlencode "rid=228908" --data-urlencode "quality=auto" -D -

# 路径安全：以下均应返回 400（不要用它们绕过 out_dir）
curl -s -G "$BASE/api/audio" --data-urlencode "path=../../Windows/win.ini" -D -
curl -s -G "$BASE/api/audio" --data-urlencode "path=E:\\Music\\InfinityMusicDownloader\\a.mp3" -D -

# 播放列表（v1.0.0-beta.2）：新建 → 加歌 → 详情 → 下载全部（1 个 songs Job）→ 删除（不删文件）
curl -s -X POST "$BASE/api/playlists" -H "Content-Type: application/json" -d '{"name":"深夜"}'
curl -s -X POST "$BASE/api/playlist/add" -H "Content-Type: application/json" --data-raw '{"id":"pl_a1b2c3d4","items":[{"rid":"228908","name":"晴天","artist":"周杰伦"}]}'
curl -s -G "$BASE/api/playlist" --data-urlencode "id=pl_a1b2c3d4"
curl -s -X POST "$BASE/api/playlist/download" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4"}'
curl -s -X POST "$BASE/api/playlist/delete" -H "Content-Type: application/json" -d '{"id":"pl_a1b2c3d4"}'

# 读取 / 修改下载目录
curl -s "$BASE/api/config"
curl -s -X POST "$BASE/api/config" -H "Content-Type: application/json" --data-raw '{"out_dir": "E:\\Music\\InfinityMusicDownloader"}'
```

> Windows `cmd` 不支持 bash 的单引号与 `--data-urlencode` 写法；建议使用 `python imd.py ... --json`、PowerShell `Invoke-RestMethod`，或在 Git Bash / WSL 中运行以上 curl。中文参数需 UTF-8 编码。
>
> 在线试听不产生文件或任务：调用 `/api/stream` 后 `/api/jobs` 与 `out_dir` 应保持不变；需要保存请显式 `POST /api/job`（`kind:"song"`）或在界面点击「下载此曲」/结果行下载按钮。

更推荐使用 `imd.py`（自动发现端口、自动拉起服务、统一 JSON 输出）：

```bash
python imd.py guide --json
python imd.py song-search "晴天" --json
python imd.py lyric-search "从前从前有个人爱你很久" --json
python imd.py song-download 228908 --quality auto --wait --json
python imd.py album-download 1293 --quality auto --wait --json
python imd.py jobs --json
python imd.py playlists --json
python imd.py playlist <id> --json
python imd.py playlist-download <id> --wait --json
```
