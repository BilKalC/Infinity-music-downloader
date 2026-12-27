# AGENT.md — 给 Agent 的接入与操作说明（WorkBuddy / Codex / dsh / 其他）

**Infinity Music Downloader（无限音乐下载器）** 是通用本地音乐下载、播放与试听工具，六类能力：

1. **音乐搜索与下载**：按歌名/歌手搜单曲，下载单曲或结果多选批量；
2. **专辑搜索与下载**：搜专辑、看曲目、整张或勾选下载；
3. **按歌词搜歌名**：输入歌词片段（可加歌名/歌手提示），按匹配度返回歌曲并可直接下载；
4. **下载管理与配置**：任务队列与进度、取消、跳过已存在、音质降级、下载目录、多 Agent 共享。
5. **播放与试听（v1.3.0，界面能力）**：本地曲库播放 `out_dir` 中已存在的 MP3/FLAC 等本地音频；在线试听单曲/专辑/歌词结果行内「试听」，经 `/api/stream?rid=&quality=` 后端代理流式播放（默认 `mp3_128`，可选 `mp3_320`/`flac`；不落盘、不建 Job、不暴露上游直链）；支持播放/暂停、进度 seek、上一首/下一首、音量、播放列表、逐行歌词同步与点击歌词行跳转。唯一内核为原生 `<audio>` + `PlayerController` + 自绘迷你栏/大面板，歌词由 `lrc-file-parser` v2.5.0（MIT）驱动；试听面板可手动「下载此曲」，与下载队列解耦（不自动入列、不自动下载）。
6. **播放列表（1.0.0-beta.2，全入口能力）**：命名歌单存 `desktop/playlists.json`（运行期数据，不随仓库）；条目四态 `downloaded`/`downloading`/`pending`/`missing`（读详情实时计算，不落盘），混合已下载本地曲目与待下载在线曲目；建/改名/删、加歌/移除/清空、排序（added/title/artist/manual）、整列表一键批量下载（1 个 `kind:"songs"` Job，文件夹=列表名，无 20 首上限）、按列表顺序播放。HTTP `/api/playlist*`、MCP 8 个新工具（10 → 18）、CLI `playlist-*`、AI 助手 8 个新工具（6 → 14，部分需 `confirm` 确认）。

> 前四类能力同等重要，在网页界面、CLI、MCP、HTTP API 中均可见；播放与试听与 AI 助手对话框（v1.4.0）只由前端 UI 发起。**1.0.0-beta.2 的播放列表是全入口能力**（界面 / HTTP / MCP / CLI / AI 助手）。v1.4.0 时 MCP 仍为 10 个工具、CLI 无新增命令；1.0.0-beta.2 起 MCP 18 个工具（新增 8 个播放列表工具）、CLI 新增 `playlist-*` 子命令。后端在 v1.2.0 本地只读端点（`/api/library`、`/api/audio`、`/api/lyric?path=`）与 v1.3.0 在线试听端点（`GET|HEAD /api/stream?rid=&quality=`、`GET /api/lyric?rid=`）之外，v1.4.0 新增 `/api/assistant/{config,chat,reset,models}`（AI 助手配置/SSE 对话/重置会话/模型列表）；1.0.0-beta.2 新增 `/api/playlist*` 与 `/api/assistant/confirm`（SSE `confirm`）。

有三条等价路径，都指向同一个本地服务和同一个任务队列：

1. **MCP**（推荐，WorkBuddy / dsh 直接有工具，18 个）：`mcp_server.py`
2. **CLI**（任何能执行 shell 的 Agent）：`python kwdl.py ... --json` 或 `python imd.py ... --json`
3. **HTTP JSON API**：`http://127.0.0.1:8765`（只监听本机；默认端口被占用自动顺延，CLI/MCP 会自动发现并拉起服务）

服务未运行时无需手动启动：CLI / MCP 首次调用会自动在后台拉起 `server.py`（可能需要 1–3 秒）。同一时间只允许一个下载任务；已有任务运行时创建新任务返回 `code:"BUSY"`（HTTP 409）。

> 当前版本 `1.0.0`（首个正式版；下文的 v1.2.0 / v1.3.0 / v1.4.0 为公开发布前的内部迭代号，1.0.0-beta.2 为功能来源标注），`APP_ID` 仍为 `infinity-music-downloader`。播放与试听不是新的 Agent 操作入口：Agent 无法通过 MCP/CLI 让用户窗口开始播放/试听，只能通过下述只读/流式 HTTP 端点读取本地曲库、代理在线音频流与读取歌词。v1.3.0 已移除 APlayer，改为原生 `<audio>` + `PlayerController` + 自绘 UI + `lrc-file-parser`。v1.4.0 新增界面内的 **AI 助手对话框**（用户自备 OpenAI 兼容 API，模型通过 6 个工具完成搜索/下载/查任务；聊天 UI 为 vendored `deep-chat` v2.5.1（MIT），看板娘仅占位）；API Key 只存本机 `desktop/config.json` 的 `assistant.api_key`，**永不下发前端/日志/工具参数**；`/api/assistant/*` 供界面与测试使用，也可被其他本地客户端调用。**1.0.0-beta.2 起新增全入口能力「播放列表」**：AI 助手 14 个工具（6 → 14）、MCP 18 个工具（10 → 18）、CLI `playlist-*`、HTTP `/api/playlist*`、SSE `confirm` + `/api/assistant/confirm`；数据存 `desktop/playlists.json`（运行期，不随仓库）。

---

## 一、标准工作流

### A. 单曲：搜索 → 下载（单曲或多选批量）

1. `search_song(keyword="周杰伦 晴天", limit=10)` → 从 `songs[]` 选一首，记下 `rid`。
   - `songs[]` 字段：`rid`、`name`（`title` 为同值兼容别名）、`artist`、`album`、`duration`（秒）、`cover`、`has_lossless`（`true/false/null`）、`qualities[{format, bitrate, level, size, size_bytes}]`。
2. 下载单曲：`download_song(rid="228908", name="晴天", artist="周杰伦", album="叶惠美", quality="auto", lyric=true)` → 立即返回 `job_id`。
   - 也可 `download_song(keyword="周杰伦 晴天")`：取单曲搜索结果第一首。
   - 或 `download_song(rid="228908", wait=true)` 阻塞到完成（单曲通常几秒到几十秒）。
3. 多选批量：网页界面支持勾选多首后批量提交；**Agent 侧的多曲批量请走 HTTP `POST /api/job`（`kind:"songs"`）**，MCP 暂无独立的多曲批量工具；也可以用多次 `download_song` 串行下载（一次只能跑一个任务）。
4. 每 1–2 秒 `get_job_status(job_id="<id>")` 直到 `status` 为 `completed` 或 `cancelled`：
   - `progress` 0–100；`counts` 含 `done/skipped/failed/cancelled` 等计数；`current` 是当前曲目；`items[]` 是逐曲目状态。
   - 完成后向用户汇报：输出目录 `out_dir`、成功/跳过/失败数量、失败曲目及 `error`。

单曲输出：`<out_root>/<歌名 - 歌手>/01 <歌名> - <歌手>.<ext>`，同名 `.lrc`。

### B. 专辑：搜索 → 详情 → 下载

1. `search_album(keyword="叶惠美", limit=10)` → 从 `albums[]` 选一张，记下 `albumid`（例如 `1293`）。
2. （可选）`get_album(album="1293")` → 查看曲目 `tracks[]`（`index`、`rid`、`name`、`artist`、`duration`、`track`、`has_lossless`），决定是否只下部分曲目。
3. `download_album(album="1293", quality="auto", lyric=true)` → 立即返回 `job_id`。
   - 或 `download_album(album="1293", wait=true)` 阻塞到完成（整张无损专辑可能 1–5 分钟，注意客户端超时）。
   - 只想下几首：`tracks=[1,3,5]`（1 起始的曲目序号）或 `rids=["228908"]`；两者同时传取交集。
   - 只想要无损：`quality="flac"`；只要小文件：`quality="mp3_128"`。
4. 每 1–2 秒 `get_job_status(job_id="<id>")` 直到 `status` 为 `completed` 或 `cancelled`。
5. 失败曲目可单独重试（换 `quality="mp3_128"` 往往能成），或换关键词/换专辑版本。

专辑输出：`<out_root>/<专辑名 - 歌手>/<原曲目序号(至少2位)> <歌名> - <歌手>.<ext>`，同名 `.lrc`；只下部分曲目仍保留原专辑序号（如 `03`、`05`）。

### C. 按歌词搜歌名 → 下载

1. `search_lyric(q="从前从前有个人爱你很久", limit=10)`：
   - `q` 支持纯歌词片段、歌词 + 歌名/歌手提示、带引号的句子；空输入报错 `请输入歌词片段或关键词`。
   - 返回 `{ok, query, limit, count, songs[], message?}`。
   - `songs[]` 字段：`rid`、`name`、`title`、`artist`、`album`、`duration`、`cover`、`has_lossless`、`lyric_snippet`（命中歌词片段）、`matched_line`（命中的原始歌词行）、`score`（0–100 匹配度，按降序）、`qualities`。
2. 选一条结果，`download_song(rid="<rid>", name="<name>", artist="<artist>", album="<album>")` 下载（单曲任务 `kind:"song"`）。
3. 无结果时 `songs: []`，并带 `message` 提示换更完整歌词或加歌名/歌手；CLI `lyric-search` 非 `--json` 模式此时打印提示并返回退出码 1，`--json` 模式仍输出 `{ok:true, count:0, songs:[], message?}`（退出码 0）。

> 匹配原理与调研结论（上游是否支持歌词检索、候选集与归一化匹配策略）见 `docs/歌词搜索调研.md`。`score` 是文本匹配度，不是版权/音质保证；结果仍可能因版权/付费无法下载。

### D. 下载管理与配置

- `get_job_status()`（不传 `job_id`）→ 最近任务列表（含其他 Agent 创建的，最近 12 个）。
- `cancel_job(job_id="<id>")` → 当前曲目中止并清理 `.part`，剩余曲目标记 `cancelled`。
- `get_config()` → `out_dir`、`port`、`base_url`、`active_job`、`cli_entry`。
- `set_out_dir(out_dir="E:\\Music\\InfinityMusicDownloader")` → 修改默认下载根目录（创建并验证可写）。
- 若返回 `BUSY`：先 `get_job_status()` 查看正在运行的任务，等待其完成或 `cancel_job` 后再创建新任务。
- 幂等：默认跳过已存在文件，适合「先下整张，再补失败曲目」；`overwrite=true` 覆盖重下。

### E. 播放与试听（只读/流式端点，v1.3.0）

播放与试听是**前端界面能力**（界面「本地曲库」→ 播放；搜索结果/专辑详情/歌词结果行内「试听」），不新增 MCP 工具或 CLI 命令。Agent 或其他客户端可用以下端点查看本地曲库、读取本地音频/歌词、代理在线试听流与在线歌词；**它们不创建任务、不触发下载、不修改文件**：

- `GET /api/library`：递归列出 `out_dir` 下已存在且非空的本地音频（`mp3/flac/m4a/ogg/wav/aac`）及同名 `.lrc` 状态；只返回相对路径，不返回绝对路径，不列出非音频文件/目录项。
- `GET /api/audio?path=<相对路径>`（支持 `HEAD`）：流式返回 `out_dir` 内的本地音频；支持 HTTP Range（`206`/`416`、`Accept-Ranges: bytes`、`Content-Range`），`Content-Type` 按扩展名（`mp3→audio/mpeg`、`flac→audio/flac`、`m4a→audio/mp4`、`ogg→audio/ogg`、`wav→audio/wav`、`aac→audio/aac`）。
- `GET|HEAD /api/cover?path=<相对路径>` 或 `?rid=<rid>&name=&artist=`（**1.0.0-beta.2 增量**）：专辑封面图片（`image/jpeg|png|gif|webp`）；本地曲目按「同目录封面图 → 音频内嵌封面（ID3v2 APIC / FLAC PICTURE / MP4 covr）→ kuwo 搜索封面并缓存」解析，`desktop/cover_cache/` 为运行期缓存；仅允许 out_dir 内音频路径、仅下载 kuwo 域名图片；无封面 404。`/api/library` 的 track 带 `cover` URL。
- `GET /api/lyric?path=<相对路径>`：传音频相对路径或同名 `.lrc` 路径；存在则返回 `200 text/plain; charset=utf-8`（UTF-8，去 BOM）；无同名 `.lrc` 返回 `200` 空响应体（不是 404）。
- `GET|HEAD /api/stream?rid=<rid>&quality=mp3_128`（**v1.3.0 在线试听代理**）：`rid` 必填；`quality` 默认 `mp3_128`，仅允许 `mp3_128`/`mp3_320`/`flac`。后端调用 `kuwo.resolve_track_url(rid, quality)` 解析并代理上游音频流，**响应不暴露上游直链**；无 Range → 200，单段 Range（`bytes=start-end` / `bytes=start-` / `bytes=-suffix`）→ 206 + `Content-Range` + `Content-Length`，越界/无效/多段 → 416（空 body + `Content-Range: bytes */total`），`HEAD` 返回响应头无 body；`Content-Type` 为 `audio/mpeg` 或 `audio/flac`。上游忽略 Range 时后端按 `Content-Length` 自行跳过/截断；上游 416 透传 416 语义；解析失败/上游连接失败/上游非 200/206/416 → 502 JSON；缺 `rid`/非法 `quality` → 400 JSON；错误信息不包含上游直链或堆栈。**不写 `out_dir`、不缓存音频、不创建 Job、不改 `/api/jobs`、不留半开连接或临时文件**。
- `GET /api/lyric?rid=<rid>`（**v1.3.0 在线歌词**）：`kuwo.get_lyric(rid)` → 返回带时间戳的 LRC 文本（`200 text/plain; charset=utf-8`）；无歌词返回 200 空串；`rid` 为空 → 400；上游失败 → 502 JSON。同时传 `rid` 与 `path` 时优先 `rid`（`rid` 存在即走在线分支，空 `rid` 返回 400）；无 `rid` 时保持 v1.2 的 `?path=` 本地分支。

路径安全（本地三个端点共用）：`path` 必须是相对 `out_dir` 根目录的路径（推荐 `/` 分隔，服务端兼容 `\`）；空路径、含 NUL、任何 `..` 段、绝对路径（`E:\...`、`C:/...`、`/...`、`\\server\share`）、盘符、规范化/realpath 后逃出 `out_dir`（含符号链接）以及不支持的扩展名 → HTTP 400；文件不存在或不是普通文件 → HTTP 404（`/api/lyric` 无歌词例外，返回 200 空串）。详情与返回示例见 `agents/HTTP_API.md` 与 `docs/播放器升级接口契约-v1.3.md`（v1.2 本地端点历史契约见 `docs/播放器接口契约.md`）。

### F. AI 助手配置与对话（v1.4.0，界面能力；非新增 MCP/CLI 工具）

AI 助手对话框是**前端界面能力**（顶栏「AI 助手」）。Agent / 客户端可读写其配置、消费 SSE 对话，或查看 `/api/agent/guide` 的 `assistant` 对象：

- `GET /api/assistant/config` → `{ok:true, configured, base_url, model, has_key}`；**不含 api_key**；`configured = base_url && model && has_key`。
- `POST /api/assistant/config`：`{base_url?, api_key?, model?, clear_key?}`；`api_key` 省略或空串 → 保留原 key；`clear_key:true` → 清空；非空 → 更新（strip）；省略的字段保持原值；`base_url` 必须是 http/https（去掉末尾 `/`；`file:`/`javascript:` 等 → 400）；成功返回同 GET。保存只改 `config.json` 的 `assistant` 子对象，不破坏 `out_dir`/`port`。
- `POST /api/assistant/chat`：`{id:"<会话id>", message:"<用户输入>"}` → `text/event-stream`。每帧 `data: <JSON>\n\n`，顶层 `type`+`seq`（流内从 1 递增）。事件：`delta{text}`、`tool_call{id,name,args}`、`tool_result{id,name,ok,summary?,error?,count?}`、`emotion{cue,intensity?}`、`done{finish}`（`ok`）、`error{code,message}`（发完即关流，不再发 `done`）；1.0.0-beta.2 新增第 7 类 `confirm{confirm_id,tool,action,summary,count,items?,ttl_ms}`（需确认工具先发并挂起，等 `POST /api/assistant/confirm`；拒绝/超时 `tool_result{ok:false,cancelled:true,error:"用户已取消"|"确认超时，已取消"}`、不发 `tool_call`）。前置校验失败为普通 JSON：未配置 400 `{ok:false,code:"NOT_CONFIGURED",error:"请先在设置中填写 API 地址、API Key 与模型"}`；空消息/超 4000 字/非法 id（`[A-Za-z0-9_-]{1,64}`）/body >64KB → 400；同 id 并发 → 409 `{ok:false,code:"BUSY",error:"上一条还在回复中"}`。上游错误码：`TIMEOUT`/`UPSTREAM`/`AUTH`（401/403）/`RATE_LIMIT`（429）/`TOO_MANY_ROUNDS`；message ≤120 字且已脱敏（不含 key、直链、本机路径）。
- `POST /api/assistant/reset`：`{id}` → `{ok:true}`（清空服务端内存历史 id 不存在也 ok；历史不持久化，服务重启即丢）。
- `POST /api/assistant/models`：`{}` → 用已保存配置 `GET {base_url}/models`，只透传 `{id, owned_by?, tool_call?}`，返回 `{ok:true, models:[...]}`；失败 502（脱敏）；不改配置。
- `POST /api/assistant/confirm`（1.0.0-beta.2）：`{id:"<会话id>", confirm_id:"cf_xxxxxxxx", approve:true|false}` → `{ok:true, accepted:true}`；`confirm_id` 不存在 / 已过期 / 已应答，或 `id` 与登记会话不符 → 404 `{ok:false,error:"确认已失效或不存在"}`；`approve` 非布尔或字段缺失 → 400。`/api/assistant/reset` 若有挂起确认 → 按拒绝唤醒并注销。
- 14 个工具（1.0.0-beta.2 起；v1.4.0 的 6 个 + 8 个播放列表工具；模型可调用；名称固定）：`search_music{keyword,page?,size?}`、`search_album{keyword,page?,size?}`、`search_lyric{q,limit?}`、`download_song{rid,name?,artist?}`（`kind:"song"`、`quality:"auto"`、`lyric:true`、`overwrite:false`）、`download_album{albumid,name?,artist?,rids?}`（`kind:"album"`，`rids` 必须是专辑内曲目；单次最多 20 首，超限返回失败让用户分批）、`get_job_status{id?}`；1.0.0-beta.2 新增 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（其中 `remove_from_playlist`、`delete_playlist`、`download_playlist` 需 `confirm` 确认）。工具内部直接调用 server 现有函数（不经 HTTP 回环）；工具结果回传模型前裁剪（搜索 Top 8、总 ≤3500 字）；BUSY 时返回 `{ok:false,error:"已有下载任务在跑，请等待完成或取消后再试"}`。
- 看板娘：v1.4.0 仅占位渲染器（`desktop/web/mascot/mascot_bus.js` + `renderer_placeholder.js`，纯 DOM/CSS，无 canvas/第三方库）；总线接口 `window.IMDMascot` 与契约见 `docs/对话框与看板娘预留契约.md`（v1.2）。

### G. 播放列表（1.0.0-beta.2，全入口能力）

播放列表是**全入口能力**：界面顶栏「播放列表」面板、HTTP `/api/playlist*`、MCP 8 个工具、CLI `playlist-*` 子命令与 AI 助手 8 个工具共用同一份服务端数据 `desktop/playlists.json`（**运行期数据，不随仓库**）。

- **数据**：`desktop/playlists.py` 数据层（`server.py` import；`desktop/install.py` 的 `APP_FILES` 已含 `playlists.py`），文件 `desktop/playlists.json`（`APP_DIR`，与 `config.json` 同目录），`{"version":1,"playlists":[...]}`。列表字段 `id`（`pl_`+8 位小写十六进制，`uuid4().hex[:8]`）、`name`、`created_at`、`updated_at`、`sort{mode,dir}`、`items[]`；条目 `key`（有 `rid` 用 `rid`，无 `rid` 用 `local:<path>`）、`rid?`、`path?`（相对 `out_dir`、`/` 分隔）、`name`、`artist`、`album`、`duration`、`has_lossless`、`added_at`、`source`（`search`/`library`/`assistant`）。上限：≤50 个列表、≤500 首/列表、名称 1–40 字（可重名、可空列表）；`add` 一次 ≤500 条，`rid` 与 `path` 至少给一个；本地 `path` 必须是当前曲库扫描结果里的相对路径。`PLAYLISTS_LOCK` 内读改写 + 临时文件 `os.replace` 原子写；文件缺失按空数据；JSON 损坏改名 `playlists.json.bad-<ts>` 后按空数据继续。
- **条目 `state`**（每次读详情实时计算，不落盘，按顺序先命中先得）：`downloading`（`JOBS` 中 `queued/running` 任务有同 `rid` 且 item 状态 ∈ `pending/resolving/downloading`）→ `downloaded`（`path` 非空且在曲库）→ `missing`（`path` 非空但不在曲库）→ `pending`（其余）。下载完成后按 `job.snapshot()["items"]` 的 `done`/`skipped` 且 `path` 非空、`rid` 非空的条目回写相对 `path`（每次播放列表读写前、`_prune_jobs()` 之前调用 `_reconcile_playlist_items()`）。
- **HTTP**：`GET/POST /api/playlists`、`GET /api/playlist?id=`、`POST /api/playlist/{rename,delete,add,remove,clear,sort,reorder,download}`；`POST /api/playlist/download` 为整列表待下载曲目创建**恰好 1 个 `kind:"songs"` Job**（`collection.name`=列表名，`quality:"auto"`、`lyric:true`、`overwrite:false`，**不设 20 首上限**）；无待下载 → 400「没有待下载的曲目」；有任务在跑 → 409 `BUSY`。**删列表 / 清空 / 移除永不删除本地音频文件。** 字段、错误码与 curl 见 `agents/HTTP_API.md` 第 6 节。
- **MCP 8 个新工具**（第 11–18 个）：`list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（MCP 不弹确认；`delete_playlist` 调用前请先向用户确认）。
- **CLI**：`playlists`、`playlist <id>`、`playlist-create <name>`、`playlist-add <id> <rid>...`、`playlist-remove <id> <key-or-rid>...`、`playlist-rename <id> <name>`、`playlist-clear <id>`、`playlist-delete <id>`、`playlist-sort <id> <added|title|artist|manual> [--desc]`、`playlist-reorder <id> <key>...`、`playlist-download <id> [--wait]`（均支持 `--json`）。
- **AI 8 个工具**同上：其中 `remove_from_playlist`（`all:true` 即清空）、`delete_playlist`、`download_playlist` 会先发 SSE `confirm` 事件并挂起等 `POST /api/assistant/confirm {id, confirm_id, approve}` 确认（60 秒超时视为取消）；取消时 `tool_result{cancelled:true}`（**不是 error cue**），不发 `tool_call`。
- **边界**：不做 m3u/文本导入导出、列表封面、合并/复制、云同步；播放列表数据只在 `desktop/playlists.json`（运行期，不随仓库），不写 `config.json`/`out_dir`/`localStorage`。

---

## 二、MCP 工具一览（18 个）

服务端：`desktop/mcp_server.py`（stdio，换行分隔 JSON-RPC 2.0，协议版本 2024-11-05）。共 18 个工具：v1.1.0 的 10 个 + 1.0.0-beta.2 新增 8 个播放列表工具（v1.2.0 / v1.3.0 / v1.4.0 未新增）。
`initialize` 的 `serverInfo`：`{"name":"infinity-music-downloader","title":"Infinity Music Downloader（无限音乐下载器）","version":"1.0.0"}`。
MCP 配置键保持不变（历史兼容键名）：WorkBuddy `kuwo-downloader`；dsh `infinity-music-downloader-mcp`（`serverName: infinity-music-downloader`）。

工具参数均为 JSON；返回值是 `{"ok": true, ...}` 或 `{"ok": false, "error": "..."}`（工具 `isError=true`；若为服务端错误还会带 `code`，如 `BUSY`、`NO_JOB`）。

### `search_album(keyword, limit=10)`
按关键词搜索专辑。`limit` 1–30，默认 10。
返回 `{ok, keyword, albums[]}`：`albumid`、`name`、`artist`、`track_count`、`pub`（发行日期）、`company`、`cover`、`info`、`lang`。

### `get_album(album)`
`album` 可为专辑 ID、专辑链接（`https://www.kuwo.cn/album_detail/1293`）或专辑名关键词（取搜索第一条，`matched_by="keyword_search"`）。
返回 `{ok, matched_by, album{...}, track_count, tracks[{index, rid, name, artist, duration, track, has_lossless}]}`（`index` 为 1 起始序号，`track` 为上游曲目序号）。

### `download_album(album, tracks?, rids?, quality="auto", lyric=true, overwrite=false, out_dir?, wait=false, timeout=900)`
- 任务类型 `kind:"album"`。
- `quality`：`auto`（优先 FLAC，自动降级）、`flac`、`mp3_320`、`mp3_128`。
- `tracks`：1 起始的曲目序号数组，如 `[1,3,5]`；`rids`：按 rid 精确选择；同时传取交集；都不传=整张专辑。
- `overwrite=false`（默认）时已存在同名音频会跳过（`status="skipped"`），适合中断后重跑续下。
- `out_dir` 可临时覆盖默认根目录；输出到 `<out_dir>/<专辑名 - 歌手>/<序号 歌名 - 歌手>.<ext>`，歌词为同名 `.lrc`。
- `wait=false` 返回：`{ok, job_id, status, kind, title, album:{albumid,name,artist}, total, out_dir, tracks:[{index,rid,title}], message}`。
- `wait=true` 返回：上述字段 + `job`（压缩版快照）+ `message`（任务完成 / 任务被取消 / 等待超时仍在后台）。

### `search_song(keyword, limit=10)`
按歌名/歌手搜索单曲。`limit` 1–30，默认 10。
返回 `{ok, keyword, count, songs[]}`：`rid`、`name`、`title`、`artist`、`album`、`duration`、`cover`、`has_lossless`、`qualities[{format, bitrate, level, size, size_bytes}]`。

### `download_song(keyword? | rid?, name?, artist?, album?, quality="auto", lyric=true, overwrite=false, out_dir?, wait=false, timeout=900)`
- 任务类型 `kind:"song"`。
- 传 `keyword` 时自动取单曲搜索结果第一首；或传 `rid`（可同时传 `name`/`artist`/`album` 便于命名，`name` 缺省用 `rid`）。
- 返回：`{ok, job_id, status, kind, title, total, track:{rid,title,artist}, out_dir, message}`；`wait=true` 时加 `job`（压缩版快照）。
- 输出到 `<out_root>/<歌名 - 歌手>/01 <歌名> - <歌手>.<ext>`，同名 `.lrc`。

### `search_lyric(q, limit=10)`（v1.1.0 新增，第 10 个工具；v1.2.0 / v1.3.0 / v1.4.0 工具列表未变）
按歌词片段或关键词搜歌名。`q` 必填；`limit` 1–30，默认 10。
返回 `{ok, query, limit, count, songs[], message?}`；`songs[]` 字段：`rid`、`name`、`title`、`artist`、`album`、`duration`、`cover`、`has_lossless`、`lyric_snippet`、`matched_line`、`score`（0–100，降序）、`qualities`。
拿到 `rid` 后可直接 `download_song(rid=..., name=..., artist=..., album=...)`。

### `get_job_status(job_id?)`
- 传 `job_id`：`{ok, job:{id, kind, title, status, progress, counts, out_dir, quality, current, items[]}}`。
- 不传：`{ok, jobs:[{id, kind, title, status, progress, album, total, counts, out_dir, created}]}`（最近 12 个）。
- `items[]`（压缩版）：`index`、`rid`、`title`、`status`、`percent`、`format`、`bitrate`、`total`、`path`、`lyric_path`、`note`、`error`。
- 状态枚举：任务 `queued → running → completed | cancelled`；曲目 `pending | resolving | downloading | done | skipped | failed | cancelled`。
- 曲目失败时 `error` 是中文原因（如「无法获取下载地址（可能无版权或需付费）」）。

### `cancel_job(job_id)`
取消任务（专辑/单曲/多曲合集通用）：当前曲目中止（`.part` 删除），剩余曲目标记 `cancelled`。返回 `{ok, job:<压缩快照>}`。

### `get_config()`
返回 `{ok, config:{out_dir, port}, base_url, active_job, cli_entry}`；`active_job` 为 `null` 或 `{id, kind, title, album, progress, total}`。

### `set_out_dir(out_dir)`
修改默认下载根目录（创建并验证可写）。返回 `{ok, config, message:"默认下载目录已更新"}`。之后的下载任务若不传 `out_dir` 就保存到这里。

### 播放列表工具（1.0.0-beta.2 新增，第 11–18 个）

共用约定：播放列表 = 用户自定义歌单，混合已下载本地曲目 / 待下载在线曲目；删除、清空、移除都不会删除本地音频文件；`download_playlist` 会整列表建 1 个下载任务（先跳过已下载 / 下载中），返回 `job_id` 后像 `download_album` 一样用 `get_job_status` 轮询。**MCP 侧不弹确认**（调用方是 Agent 的显式调用）；`delete_playlist` 调用前请先向用户确认。

#### `list_playlists()`
等价 `GET /api/playlists` 摘要：`{ok, count, playlists:[{id,name,count,downloaded,pending,...}]}`。

#### `get_playlist(id? | name?)`
`id` 直取；只给 `name` 时精确匹配，0 个或多个同名 → `ok:false` 并在 `error` 里列候选（`id,name,count`）让用户追问；返回 `id` 与**前 30 条**条目（`key,rid,name,artist,state`）与各状态计数。

#### `create_playlist(name, items?)`
创建（可同时带 items，走与 `/api/playlists` + `/api/playlist/add` 同一套校验）；返回新 `id` 与摘要。

#### `add_to_playlist(playlist_id?, name?, items)`
`playlist_id` 优先，否则按 `name` 唯一匹配（不唯一 → `ok:false` 让模型问用户）；items 1–50 条，按 key 去重；返回 `added / skipped`。

#### `remove_from_playlist(id, keys?, all?)`（AI 助手侧需确认）
移除指定 key（按 key 或 rid 都接受）或 `all:true` 清空（**清空不是删列表**）；`keys` 与 `all` 至少给一个；`all:true` 时 action 记 `clear_playlist`。

#### `rename_playlist(id, name)`
改名。

#### `delete_playlist(id)`（AI 助手侧需确认）
删除列表（不删文件）。

#### `download_playlist(id)`（AI 助手侧需确认）
等价 `POST /api/playlist/download` 的内部函数（整列表 1 个 `kind:"songs"` Job；**确认后不限 20 首**；无待下载 → `ok:false`；BUSY → `ok:false`「已有下载任务在跑，请等待完成或取消后再试」）。

---

## 三、CLI（`kwdl.py` / `imd.py`）

路径：`<安装目录>\kwdl.py`（默认 `F:\Apps\InfinityMusicDownloader\kwdl.py`）；仓库根目录 `python imd.py ...` 会转发到 `desktop/kwdl.py`。加 `--json` 输出 UTF-8 JSON，便于 Agent 解析；`--wait` 阻塞到完成（退出码：0 成功；2 有失败曲目或出错；非 `--json` 的搜索命令无结果时为 1）。v1.2.0 / v1.3.0 / v1.4.0 **均没有新增 CLI 命令**，以下命令与 v1.1.0 相同。

```bash
python imd.py ping --json
python imd.py song-search "周杰伦 晴天" --json          # 别名：search
python imd.py song-download 228908 --quality auto --wait --json
python imd.py song-download "周杰伦 晴天" --quality mp3_320 --wait --json
python imd.py lyric-search "从前从前有个人爱你很久" --json
python imd.py lyric-search "从前从前有个人爱你很久" --limit 5 --json
python imd.py album-search "叶惠美" --json
python imd.py album 1293 --json
python imd.py album-download "叶惠美" --quality auto --lyric --wait --json
python imd.py album-download "https://www.kuwo.cn/album_detail/1293" --tracks 1,3,5 --quality flac --no-lyric --wait --json
python imd.py job <job_id> --json
python imd.py jobs --json
python imd.py cancel <job_id>
python imd.py config --out "E:\Music\InfinityMusicDownloader" --json
python imd.py set-dir "E:\Music\InfinityMusicDownloader" --json
python imd.py guide --json      # 打印机器可读的接口/路径信息
python imd.py playlists --json  # 1.0.0-beta.2：播放列表摘要
python imd.py playlist <id> --json
python imd.py playlist-create "深夜" --json
python imd.py playlist-add <id> 228908 238210 --json
python imd.py playlist-download <id> --wait --json
```

- `song-search` / `lyric-search` 的 `--json` 输出分别含 `songs[]`（单曲字段齐全，含 `name/title/artist/album/duration/cover/has_lossless/qualities`）与 `{ok, query, limit, count, songs[], message?}`。
- `song-download` 创建 `kind:"song"` 任务；`album-download` 创建 `kind:"album"` 任务；`--json` 输出完整 `job` 快照（`--json --wait` 为 `{"ok": true, "job": { ...完整快照..., "items": [ ... ] }}`）。
- `song-download` 支持位置参数关键词、`--rid`、`--name`、`--artist`、`--quality`、`--lyric/--no-lyric`、`--overwrite/--no-overwrite`、`--out`、`--wait`、`--timeout`。
- `album-download` 支持 `--tracks 1,3,5` / `--rids`、`--quality`、`--lyric/--no-lyric`、`--overwrite/--no-overwrite`、`--out DIR`、`--wait`、`--timeout`。
- 多曲批量（`kind:"songs"`）没有独立 CLI 子命令；请用 HTTP `POST /api/job`（见下）。
- `job <id> --watch` 可持续等待；`jobs` 显示任务类型（专辑/单曲/多曲合集）与标题。
- 1.0.0-beta.2 新增 `playlist-*` 子命令：`playlists`、`playlist <id>`、`playlist-create <name>`、`playlist-add <id> <rid>...`、`playlist-remove <id> <key-or-rid>...`、`playlist-rename <id> <name>`、`playlist-clear <id>`、`playlist-delete <id>`、`playlist-sort <id> <added|title|artist|manual> [--desc]`、`playlist-reorder <id> <key>...`、`playlist-download <id> [--wait]`；全部支持 `--json`，CLI 不弹确认。

## 四、HTTP API（`http://127.0.0.1:<port>`）

多数响应为 JSON，成功含 `"ok": true`；失败为非 2xx + `{"ok": false, "error": "...", "code"?: "..."}`。例外：`/api/audio`、`/api/stream` 成功时返回音频字节流（`audio/*`，支持 `200`/`206`，`HEAD` 只返回响应头、无响应体）；`/api/lyric` 成功时返回 `text/plain; charset=utf-8`（无歌词 200 空串）；这些端点的 400/404/502 错误仍为 JSON，`416` 为空响应体（`Content-Length: 0`）+ `Content-Range: bytes */total`。
`code`：`BUSY`（已有任务在跑，HTTP 409）、`NO_JOB`（任务不存在/服务重启，HTTP 404）；上游失败 HTTP 502；参数错误 HTTP 400。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/ping` | 健康检查：`{ok, app:"infinity-music-downloader", version:"1.0.0"}` |
| GET | `/api/search/song?keyword=<kw>&page=1&size=12` | 搜索单曲 → `songs[]`（含时长/封面/音质） |
| GET | `/api/search/album?keyword=<kw>&page=1&size=12` | 搜索专辑 → `albums[]`（`q` 旧参数也接受） |
| GET | `/api/album/search?q=<kw>&page=1&size=12` | 搜索专辑（旧端点，保留） |
| GET | `/api/search/lyric?q=<歌词>&limit=10` | 按歌词搜歌名 → `{query,limit,count,songs[],message?}` |
| GET | `/api/album?id=<id或链接或关键词>` | 专辑详情 → `album`, `tracks[]` |
| POST | `/api/job` | 创建任务（`kind: album/song/songs`，body 见下）→ `{ok, job}` |
| GET | `/api/job?id=<job_id>` | 任务快照（含 `kind`、`title`、逐曲目 `items`）；**`id` 是 query 参数** |
| GET | `/api/jobs` | 最近 12 个任务（跨 Agent 共享） |
| POST | `/api/job/cancel` | `{"id": "<job_id>"}` |
| GET / POST | `/api/config` | 读取 / 修改 `{"out_dir": "...", "default_quality": "auto\|flac\|mp3_320\|mp3_128"}`（两项可单给；锁内原子写+写后读回校验；损坏配置拒绝覆盖并在 GET 附 `config_error`）；`POST /api/job` 省略 `quality` 时用 `default_quality` |
| POST | `/api/browse-folder` | `{"current": "<当前目录>"}`，弹出 Windows 原生文件夹选择框 → `{ok, cancelled, path}`（需人工交互） |
| POST | `/api/open-folder` | `{"id": "<job_id>"}` 或 `{"target": "out"}`，在资源管理器打开目录 |
| POST | `/api/shutdown` | 关闭本地服务（下载中勿调用） |
| GET | `/api/library` | **本地曲库（只读）**：`{ok, count, tracks[]}`，递归列出 `out_dir` 内非空音频及同名 `.lrc` 状态 |
| GET / HEAD | `/api/audio?path=<相对路径>` | **本地音频流（只读）**：200 全量 / 206 Range / 416 越界 / 404 不存在 / 400 非法路径；见下 |
| GET / HEAD | `/api/cover?path=<相对路径>` / `?rid=<rid>&name=&artist=` | **专辑封面（1.0.0-beta.2 增量）**：sidecar → 内嵌封面 → kuwo 搜索并缓存；200 图片 / 404 无封面 / 400 非法参数；见下 |
| GET | `/api/lyric?path=<相对路径>` | **本地同名歌词（只读）**：200 UTF-8 文本；无同名 `.lrc` 时 200 空串；非法路径 400 |
| GET / HEAD | `/api/stream?rid=<rid>&quality=mp3_128` | **在线试听代理（v1.3.0，只读流）**：默认 `mp3_128`，允许 `mp3_320`/`flac`；200 全量 / 206 Range / 416 越界 / 400 参数错误 / 502 上游失败；不落盘、不建 Job、不暴露直链；见下 |
| GET | `/api/lyric?rid=<rid>` | **在线歌词（v1.3.0，只读）**：200 UTF-8 LRC；无歌词 200 空串；缺 rid 400；上游失败 502；`rid` 与 `path` 同传优先 `rid` |
| GET | `/api/assistant/config` | **AI 助手配置（v1.4.0）**：`{ok, configured, base_url, model, has_key}`，不含 api_key |
| POST | `/api/assistant/config` | **保存 AI 助手配置（v1.4.0）**：`{base_url?, api_key?, model?, clear_key?}`；api_key 省略/空串保留，`clear_key:true` 清空；非法 base_url 400 |
| POST | `/api/assistant/chat` | **AI 对话 SSE（v1.4.0）**：`{id, message}` → `text/event-stream`；事件 `delta/tool_call/tool_result/emotion/done/error`（1.0.0-beta.2 新增第 7 类 `confirm`），`seq` 自增；未配置 400 `NOT_CONFIGURED`；同 id 并发 409 `BUSY` |
| POST | `/api/assistant/reset` | **重置会话历史（v1.4.0）**：`{id}` → `{ok:true}` |
| POST | `/api/assistant/models` | **拉取上游模型列表（v1.4.0，可选）**：`{}` → `{ok:true, models:[{id, owned_by?, tool_call?}]}`；失败 502 |
| POST | `/api/assistant/confirm` | **AI 确认应答（1.0.0-beta.2）**：`{id, confirm_id, approve:true\|false}` → `{ok:true, accepted:true}`；失效/已应答/会话不符 404；`approve` 非布尔 400 |
| GET | `/api/playlists` | **播放列表摘要（1.0.0-beta.2）**：`{ok, count, playlists:[{id,name,count,downloaded,pending,downloading,missing,created_at,updated_at,sort}]}`（按 created_at 倒序，不含 items） |
| POST | `/api/playlists` | 新建播放列表 `{name}` → `{ok, playlist}`；名称 1–40 字、≤50 个列表，非法 400 |
| GET | `/api/playlist?id=<id>` | **播放列表详情**：`items[]` 含 `key,rid,path,name,artist,album,duration,has_lossless,state,added_at,source` 与四态计数；不存在 404 |
| POST | `/api/playlist/rename` | 改名 `{id, name}` → `{ok, playlist}` |
| POST | `/api/playlist/delete` | 删除列表 `{id}` → `{ok:true}`（**不删任何本地音频文件**） |
| POST | `/api/playlist/add` | 加歌 `{id, items:[…]}` → `{ok, added, skipped, playlist}`；同列表 key 去重；`path` 必须在曲库内；≤500 首/列表 |
| POST | `/api/playlist/remove` | 移出 `{id, keys:[…]}` → `{ok, removed, count}` |
| POST | `/api/playlist/clear` | 清空条目 `{id}` → `{ok, removed}`（保留列表与 sort） |
| POST | `/api/playlist/sort` | 排序 `{id, mode:"added"\|"title"\|"artist"\|"manual", dir?}` → `{ok, playlist}`（立即落到 items 并落盘） |
| POST | `/api/playlist/reorder` | 手动顺序 `{id, keys:[…]}`（必须为全部 key 的排列，否则 400）→ `{ok:true}`，`sort={mode:"manual",dir:"asc"}` |
| POST | `/api/playlist/download` | 整列表待下载 → **1 个 `kind:"songs"` Job**（文件夹=列表名，无 20 首上限）→ `{ok, job, queued, skipped}`；无待下载 400；BUSY 409 |
| GET | `/api/agent/guide` | 机器可读能力说明（端点、18 个 MCP 工具、CLI 示例、任务体示例、`player` 对象、`playlists` 对象） |

完整字段、响应示例与 curl 见 `agents/HTTP_API.md` 与 `docs/产品重定位接口契约.md`。

### 播放与试听端点（v1.3.0，只读/流式）

以下端点供前端/其他客户端读取本地曲库、流式播放本地音频与歌词、代理在线试听音频流与在线歌词；**不创建任务、不触发下载、不修改文件**。其中在线试听（`/api/stream`、`/api/lyric?rid=`）**不落盘、不缓存音频文件、不建 Job、不改任务队列、不暴露上游直链**；试听面板的「下载此曲」是显式用户动作（走现有单曲下载入口），与试听/下载队列解耦。当前契约以 `docs/播放器升级接口契约-v1.3.md` 为准（v1.2 本地端点历史契约见 `docs/播放器接口契约.md`；双端契约同步见 `core/CONTRACT.md`）。

**`GET /api/library`** → `{"ok": true, "count": N, "tracks": [...]}`；`out_dir` 不存在/为空时 `{ok:true,count:0,tracks:[]}`。`tracks[]` 字段：
`id`（同 `path`）、`path`（相对 `out_dir`，`/` 分隔）、`cover`（`/api/cover?path=<urlencoded 相对路径>`，1.0.0-beta.2 增量）、`filename`、`folder`（根目录为 `""`）、`title`（去开头曲目序号、按最后一个 ` - ` 拆出的歌名）、`artist`（拆不出时 `""`）、`album`（所在文件夹名，根目录为 `本地曲库`）、`ext`、`size`、`mtime`、`has_lyric`、`lyric_path`（同名 `.lrc` 存在时为相对路径，否则 `null`）。只返回 `size > 0` 的普通音频文件（`mp3/flac/m4a/ogg/wav/aac`），忽略非音频/零字节/`.part`；按 `folder`、`filename` 不区分大小写稳定排序；不返回 Windows 绝对路径。

**`GET /api/audio?path=<相对路径>`**（亦支持 `HEAD`，返回相同响应头、无响应体）：

- 无 `Range`：HTTP 200，`Accept-Ranges: bytes`、`Content-Length: <文件字节数>`、`Content-Type` 按扩展名，完整流式返回。
- `Range: bytes=start-end`、`bytes=start-`、`bytes=-suffix`：HTTP 206 + `Content-Range: bytes start-end/total` + `Content-Length: end-start+1` + `Accept-Ranges: bytes`，按字节精确返回。
- 范围无效/越界/多段 Range：HTTP 416，空响应体（`Content-Length: 0`）+ `Content-Range: bytes */total` + `Accept-Ranges: bytes`；文件不存在/非普通文件/0 字节音频：HTTP 404；非法路径/扩展名：HTTP 400。
- `Content-Type`：`mp3→audio/mpeg`、`flac→audio/flac`、`m4a→audio/mp4`、`ogg→audio/ogg`、`wav→audio/wav`、`aac→audio/aac`。
- 分块流式发送，不把大文件整体读入内存；客户端中断时安静结束。
- `path` 是相对 `out_dir` 的路径（推荐 `/`，兼容 `\`）；拒绝 `..`、绝对路径/盘符/UNC、符号链接逃逸、NUL、空路径与不支持的扩展名（400）。**不要传 `E:\...` 绝对路径。**

**`GET|HEAD /api/cover?path=<相对路径>` / `?rid=<rid>&name=<歌名>&artist=<歌手>`**（1.0.0-beta.2 增量）：成功 → 200 图片字节（`Content-Type: image/jpeg|png|gif|webp`，`Cache-Control: private, max-age=3600`）；无封面 → 404 JSON；缺参数/非法路径/非音频扩展名 → 400 JSON。解析顺序：同目录 sidecar（`cover/folder/front/album/封面` 或 `<stem>` 的 jpg/jpeg/png/webp）→ 内嵌封面（ID3v2 APIC / FLAC PICTURE / MP4 covr）→ 用歌名/歌手（或 rid 精确命中）经 `kuwo.search_music` 找封面并下载缓存到 `desktop/cover_cache/`（运行期数据，不入库、不进安装包）；远程只允许 kuwo 域名、图片魔数校验、≤8 MiB。只读：不改音频/歌词/播放列表、不建 Job。

**`GET /api/lyric?path=<相对路径>`**：`path` 可传音频相对路径或同名 `.lrc` 路径，内部解析为同主名 `.lrc`。存在 → HTTP 200，`Content-Type: text/plain; charset=utf-8`，UTF-8 文本（去 BOM）；不存在 → HTTP 200 空响应体（`Content-Length: 0`），不返回 404；非法路径或非音频/`.lrc` 扩展名 → HTTP 400。只读取对应同名 `.lrc`，不返回其他文件文本。

**`GET|HEAD /api/stream?rid=<rid>&quality=<quality>`**（v1.3.0，在线试听代理）：

- 参数：`rid` 必填（缺失/空 → 400 JSON `{"ok":false,"error":"缺少 rid"}`）；`quality` 默认 `mp3_128`，仅允许 `mp3_128`、`mp3_320`、`flac`（其他值 → 400 JSON）。
- 解析与代理：调用 `kuwo.resolve_track_url(rid, quality)`（内部复用 `quality_candidates`/`get_download_url`，`bitrate < 16` 占位音频被拒绝）；由后端请求上游并转发字节流，**响应中不暴露上游直链**。
- 状态与响应头：无 `Range` → 200，`Content-Type` 按实际格式（`audio/mpeg` 或 `audio/flac`），`Accept-Ranges: bytes`，`Content-Length`（上游提供时），流式转发；单段 `Range`（`bytes=start-end` / `bytes=start-` / `bytes=-suffix`）→ 206 + `Content-Range: bytes start-end/total` + `Content-Length: end-start+1` + `Accept-Ranges: bytes`；上游忽略 Range 返回 200 时后端按上游 `Content-Length` 自行跳过/截断并返回 206（上游不提供长度 → 502 JSON）；上游 416 → 透传 416（`Content-Range: bytes */total`，空 body）或等价 416；`HEAD` → 与无 Range GET 相同的头（`Content-Type`、`Accept-Ranges`、`Content-Length` 总长）且无 body。
- 错误（发送音频头之前，均为 JSON `{"ok":false,"error":"..."}`，非 2xx）：缺 `rid`/非法 `quality` → 400；解析失败、上游连接失败、上游非 200/206/416 → 502（如「无法解析试听地址（可能无版权或需付费）」「在线试听上游连接失败」），不包含上游直链或内部堆栈；客户端中途断开 → 安静结束并关闭上游连接，不留半开连接/临时文件/Job。
- 副作用：**不写 `out_dir`、不缓存音频、不创建 Job、不改变 `/api/jobs`**；只读代理。

**`GET /api/lyric?rid=<rid>`**（v1.3.0，在线歌词）：存在 `rid` 参数时走在线分支，`kuwo.get_lyric(rid)` → 200 `text/plain; charset=utf-8` 带时间戳 LRC；无歌词 → 200 空串；`rid` 为空 → 400 JSON；上游失败 → 502 JSON。同时传 `rid` 与 `path` 时优先 `rid`（`rid` 存在即走在线分支，空 `rid` 返回 400）；无 `rid` 时走上面的 `?path=` 本地分支，行为不变。

> 说明：`/api/audio`、`/api/stream` 与 `/api/lyric` 成功时返回二进制音频流/纯文本，不是 JSON；400/404/502 错误为 JSON `{"ok":false,"error":"..."}`，416 为空响应体 + `Content-Range: bytes */total`。上述端点不要求 `POST`，也不接受创建任务的参数。`/api/agent/guide` 的 `player` 对象新增 `engine:"native"`、`stream`、`online_lyric`、`online_qualities` 字段（保留 `library/audio/lyric/formats/range/note`），`capabilities` 第 5 项更新为本地播放 + 在线试听。

### `POST /api/job` 请求体

**album（旧格式保留；省略 `kind` 等价于 `album`）**

```json
{
  "kind": "album",
  "album": {"albumid": "1293", "name": "叶惠美", "artist": "周杰伦", "cover": ""},
  "tracks": [
    {"rid": "238210", "name": "以父之名", "artist": "周杰伦", "duration": 342, "has_lossless": true, "no": 1},
    {"rid": "228908", "name": "晴天", "artist": "周杰伦", "duration": 269, "has_lossless": true, "no": 3}
  ],
  "quality": "auto",
  "lyric": true,
  "overwrite": false,
  "out_dir": null
}
```

**song（单曲）**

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

**songs（多曲批量）**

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

- 通用：`quality ∈ {"auto","flac","mp3_320","mp3_128"}`（非法值按 `auto`）；`lyric` 默认 `true`；`overwrite` 默认 `false`；`out_dir` 可选；`tracks` 最多 500 首；缺少 `rid` 返回 400；`kind` 仅支持 `song/songs/album`，其他返回 400；已有任务运行时返回 409 `BUSY`。
- 输出目录：
  - album → `<out_root>/<专辑名 - 歌手>/<原曲目序号(至少2位)> <歌名> - <歌手>.<ext>`
  - song → `<out_root>/<歌名 - 歌手>/01 <歌名> - <歌手>.<ext>`
  - songs → `<out_root>/<collection.name - collection.artist>/01 <歌名> - <歌手>.<ext>`（按提交顺序 1..N；`collection` 省略时默认 `name="单曲合集"`）
  - 同名 `.lrc`；默认跳过已存在；`.part` 中断/取消时清理。
- 任务快照字段：`id`、`kind`、`title`、`status`、`album`、`quality`、`lyric`、`overwrite`、`out_root`、`out_dir`、`created`、`started_at`、`finished_at`、`counts`、`finished`、`total`、`progress`、`current`、`items[]`。`song` 的 `album` 为 `{albumid:"",name:歌名,artist,cover}`，`songs` 的 `album` 为 `{albumid:"",name:合集名,artist,cover}`（旧客户端兼容）。

## 五、注意事项（给 Agent）

- **能力边界**：前四类为搜索与下载（音频 + 同名 `.lrc` 歌词）；v1.3.0 的**播放与试听**包括：本地播放（界面「本地曲库」→ 播放 `out_dir` 中已存在的本地音频）与在线试听（单曲/专辑/歌词结果行内「试听」，经 `/api/stream` 后端代理流式播放）。在线试听**不落盘、不建 Job、不改任务队列、不缓存、不暴露上游直链**；试听面板「下载此曲」是显式用户动作（走现有单曲下载入口），与试听/下载队列解耦；**不做「下载完成自动加入播放列表」联动，试听不会自动下载**。无账号体系、不绕过付费墙。时长/音质/封面仅用于识别与选择。付费/版权受限曲目服务端可能返回降级音质或无法解析；如实向用户汇报失败原因，不要编造成功。
- **播放与试听相关**：v1.3.0 播放器为原生 `<audio>` + `PlayerController` + 自绘迷你栏/大面板，歌词由本地 vendored `lrc-file-parser` v2.5.0（MIT）解析，不访问运行时 CDN；`/api/library`、`/api/audio`、`/api/lyric?path=`、`/api/stream`、`/api/lyric?rid=` 只读/流式，不创建任务、不写文件。v1.3.0 已移除 APlayer 与 `desktop/web/vendor/aplayer/`（v1.2.0 历史见 `docs/验收记录-v1.2.0.md`）。**无头 Chromium 自测 26/26 与真实 WebView2 独立窗口（159.0.4402.78，1184×781）50/50 检查均通过**：0 exception / 0 console error / 0 warning / 0 unhandled rejection，15 次预期 `ERR_ABORTED`；`engine==='native'`、`audioElements=1`、无 APlayer；本地 MP3/FLAC、206 seek、音量、歌词高亮/点击跳转；在线 `228908` 3.13s 起播且不建 Job/不落盘、`/api/jobs` 0→0、`out_dir` 6→6 不变、`/api/library` 3 首；专辑预览队列 11、歌词预览队列 10；390px 无溢出；刷新无残留。**边界**：真实窗口未点击「下载此曲」（仅确认显示；显式点击逻辑由前端 mock 验证），在线试听仅约 3 秒，**Android 真机与打包产物离线验证仍待后续**。完整结果见 `docs/验收记录-v1.3.0.md`。如用户反馈无法播放，先检查服务是否为 v1.3.0、本地音频是否位于当前 `out_dir`、在线 `rid`/`quality` 是否合法、WebView2/Chromium 解码能力；界面会显示可见错误（不静默失败）。
- **在线试听相关**：`/api/stream` 只支持 `quality=mp3_128|mp3_320|flac`（默认 `mp3_128`）；上游失败返回 502 JSON，错误信息不含上游直链；试听不产生文件、不产生任务，`/api/jobs` 与 `out_dir` 不变。如用户想保存试听曲目，请引导其显式点击「下载此曲」或结果行下载按钮（创建 `kind:"song"` 任务）；不要把试听描述为下载或自动入队。
- **播放列表（1.0.0-beta.2）**：`desktop/playlists.json`（运行期数据，不随仓库）是唯一存储；条目四态 `downloaded`/`downloading`/`pending`/`missing` 读详情实时计算，不落盘。删列表 / 清空 / 移除**永不删除本地音频文件**。`POST /api/playlist/download` 为整列表待下载创建 1 个 `kind:"songs"` Job（文件夹=列表名，无 20 首上限），无待下载 400、已有任务 409 `BUSY`；`download_song`/`download_album` 的 20 首上限不变。播放列表接口只返回相对 `out_dir` 的 `path`；不要直接改 `playlists.json`（走服务接口，`PLAYLISTS_LOCK` 原子写）。
- **confirm 相关**：AI 助手需确认工具（`remove_from_playlist` / `delete_playlist` / `download_playlist`）先发 SSE `confirm` 并挂起等 `POST /api/assistant/confirm`（60 秒超时按取消）；`tool_result{cancelled:true}` 是用户取消/超时，**不算 error cue**，不要重试。`/api/assistant/reset` 会按拒绝唤醒挂起确认。
- **版权**：下载内容仅供用户个人学习研究/备份，请勿协助批量分发或商业使用。
- **路径**：默认下载目录 `E:\Music\InfinityMusicDownloader`（可在界面或 `set_out_dir` 修改）。Windows 路径含反斜杠，JSON 中需写成 `E:\\Music\\InfinityMusicDownloader`。
- **并发**：一服务一任务；`BUSY` 时等待或取消旧任务；不要另起第二个后端或直接写 `config.json`。
- **重复运行幂等**：默认跳过已存在文件，适合「先下整张，再补失败曲目」。
- **服务重启**：任务状态保存在服务进程内存中，重启后旧 `job_id` 返回 `NO_JOB`；已下载文件仍在磁盘，可重新发起任务续下（已存在自动跳过）。
- **旧版实例迁移**：新版 `APP_ID` 为 `infinity-music-downloader`；旧版实例空闲时会先自动退出再启动新版；旧版仍在下载时新版拒绝启动，避免双后端并存。等待或取消旧任务并退出旧版后重试即可。
- **目录选择**：`POST /api/browse-folder` 只能在交互式桌面会话中用；无人值守 Agent 用 `set_out_dir` / `set-dir` 指定绝对路径。
- **故障排查**：日志在 `<安装目录>\logs\server.log`、`logs\mcp.log`。若 `ensure_server` 超时或服务无响应，提示用户双击桌面「Infinity Music Downloader」或 `<安装目录>\启动.bat`，并检查 `desktop/config.json` 中的端口。
