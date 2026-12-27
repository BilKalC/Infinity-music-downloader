# AGENTS.md — Infinity Music Downloader 通用 Agent 操作手册

适用：WorkBuddy、OpenAI Codex、dsh、Claude Code、Cursor 及任何能读取本文件或执行 shell/MCP 的 Agent。

产品：**Infinity Music Downloader（无限音乐下载器）**——通用的本地音乐下载、播放与试听工具，六类能力：
**音乐搜索与下载**（单曲/多选批量）、**专辑搜索与下载**、**按歌词搜歌名**、**下载管理与配置**（任务队列、取消、跳过已存在、音质降级、下载目录、多 Agent 共享）——以上四类同等重要，在网页界面、CLI、MCP、HTTP API 中均可见；**播放与试听**（本地曲库播放 `out_dir` 中已存在的 MP3/FLAC 等音频；单曲/专辑/歌词结果行内在线试听，经 `/api/stream` 后端代理流式播放；原生 `<audio>` + `PlayerController` + 自绘迷你栏/大面板 + `lrc-file-parser` 歌词同步）为**界面能力**，不新增 MCP 工具或 CLI 命令；**播放列表（1.0.0-beta.2 新增）**为全入口能力：命名歌单（`desktop/playlists.json`）混合已下载本地曲目与待下载在线曲目、条目四态，界面 / HTTP / MCP / CLI / AI 助手均可操作。

## 1. 基本约定

- **先看进度**：接手或回到本项目，先读 [docs/项目总进度.md](docs/项目总进度.md)（当前版本、按日操作流水、功能清单、待办与已知边界）。
- 项目根：`F:/Infinity-music-downloader`；当前版本：**`1.0.0` 正式版**（2026-12-27 由 `1.0.0-beta.2` 升级；内部迭代号 v1.0–v1.4.0 为前史，规则见 `docs/决策记录.md` 第 16 条；正式版与一键安装器见第 19 条与 `docs/发布说明-1.0.0.md`）；`APP_ID = "infinity-music-downloader"`（不变）。
- 安装目录：`F:\Apps\InfinityMusicDownloader`（2026-12-24 由 E 盘迁来，详见 §4「安装目录必须随时跟进」）；默认下载目录：`E:\Music\InfinityMusicDownloader`（可在界面或 `set-dir` 修改）。
- `_private/` 为本地私有资料目录（已 gitignore）；**禁止提交到公开仓库，禁止在公开回复中引用其中的任何内容**。
- 所有运行时状态（任务队列、配置、已下载文件）由**唯一一个本地 HTTP 服务**持有，不要绕过服务直接并发写 `config.json` 或直接改任务状态。
- 服务只监听 `127.0.0.1`，默认端口 8765，被占用自动顺延（当前实际 8766，记录在 `desktop/config.json`）；实际地址以 `python imd.py ping --json` 为准。
- 服务无界面常驻无窗口；**下载进行中切勿关闭服务**，否则任务中断。
- 同一时间只允许一个下载任务在跑；已有任务运行时创建新任务会返回 `409` + `code:"BUSY"`。
- 旧版（旧 `APP_ID`）实例迁移：新版启动时会探测旧实例——旧实例空闲则先令其退出再启动；旧实例仍在执行任务时新版拒绝启动，避免双后端并存。遇到提示时先等待或取消旧任务并退出旧版，再重试。
- **v1.3.0 内核变更**：播放器已移除 APlayer，改为原生 `<audio>` + `PlayerController` + 自绘 UI + 本地 vendored `lrc-file-parser` v2.5.0（MIT）；`desktop/web/vendor/aplayer/` 不再存在；v1.2.0 的 APlayer 历史记录保留于决策记录与旧验收文档。
- **v1.4.0 新增 AI 助手对话框（界面能力）**：顶栏「AI 助手」→ 右侧对话抽屉（vendored `deep-chat` v2.5.1（MIT）承担聊天 UI；`desktop/web/vendor/deep-chat/` 离线加载），用户自备 OpenAI 兼容 API（Base URL / API Key / 模型，首次设置面板填写），后端 `/api/assistant/*` 以 OpenAI 兼容 function calling 跑 6 个工具（`search_music`/`search_album`/`search_lyric`/`download_song`/`download_album`/`get_job_status`），按契约 §3 以 SSE 推给前端；看板娘只占位（`desktop/web/mascot/mascot_bus.js` + `renderer_placeholder.js`，零依赖、无 canvas）。**API Key 只存本机 `desktop/config.json` 的 `assistant.api_key`，永不下发前端/日志/工具参数**（前端只见 `has_key`）；v1.4.0 当时未新增 MCP 工具（10 个）、未新增 CLI 子命令。
- **1.0.0-beta.2 新增「播放列表」（全入口能力）**：命名歌单存 `desktop/playlists.json`（运行期数据，不随仓库），条目四态 `downloaded`/`downloading`/`pending`/`missing`（读详情实时计算、不落盘），混合已下载本地曲目与待下载在线曲目；`/api/playlist*` 11 个端点（见 §2C 表）+ `/api/assistant/confirm` + 批量下载（整列表 1 个 `kind:"songs"` Job，文件夹=列表名，不设 20 首上限，完成后回写 `path`）；AI 助手新增 8 个播放列表工具（6 → 14），其中删列表 / 清空或移除条目 / 批量下载先经 SSE `confirm` 事件由用户确认（`POST /api/assistant/confirm`）；MCP 新增 8 个同名工具（10 → 18），CLI 新增 `playlist-*` 子命令；界面从简。**永不删除本地音频文件**。

## 2. 三种操作入口（任选其一，状态互通）

### A. 统一 CLI（推荐给所有 shell-capable Agent）

`python imd.py ...` 转发到 `desktop/kwdl.py`；安装目录中也可直接 `python kwdl.py ...`。所有命令支持 `--json`（输出 UTF-8 JSON）。

> v1.4.0 **没有新增 CLI 子命令**（AI 助手对话框也是界面能力）；本地播放、在线试听与 AI 助手均为前端界面能力，不能用于播放音频、试听或对话。**1.0.0-beta.2 新增 `playlist-*` 播放列表子命令（见下）**。

```bash
python imd.py ping                                   # 检查/自动拉起服务
python imd.py song-search "晴天" --json               # 搜索单曲（含时长/封面/可用音质）
python imd.py song-download "<rid>" --quality auto --wait --json   # 下载单曲（kind=song）
python imd.py lyric-search "从前从前有个人爱你很久" --json          # 按歌词搜歌名
python imd.py album-search "叶惠美" --json            # 搜专辑
python imd.py album "<album_id>" --json               # 查专辑曲目
python imd.py album-download "<album_id>" --quality mp3_128 --wait --json   # 下载专辑（kind=album）
python imd.py jobs --json                             # 查看所有任务（含其他 Agent 创建的）
python imd.py job <job_id> --json
python imd.py cancel <job_id> --json
python imd.py config --json
python imd.py set-dir "E:\\Music\\InfinityMusicDownloader" --json
python imd.py guide --json                            # 输出完整能力说明
python imd.py playlists --json                        # 播放列表摘要（1.0.0-beta.2）
python imd.py playlist <playlist_id> --json           # 播放列表详情
```

- `song-download` 也支持直接传关键词（取搜索结果第一首）或 `--rid` + `--name`/`--artist`。
- `album-download` 支持 `--tracks 1,3,5`、`--rids 228908,238210`、`--quality`、`--lyric/--no-lyric`、`--overwrite/--no-overwrite`、`--out`、`--wait`、`--timeout`。
- `lyric-search` 支持 `--limit N`；`song-search` 支持 `--limit N`；`search` 是 `song-search` 的兼容别名。
- 旧命令（`album-search`、`album`、`album-download`、`song-download`、`jobs`、`job`、`cancel`、`config`、`ping`、`set-dir`、`serve`）保持兼容。
- 1.0.0-beta.2 的播放列表子命令：`playlists`、`playlist <id>`、`playlist-create <name>`、`playlist-add <id> <rid>...`、`playlist-remove <id> <key-or-rid>...`、`playlist-rename <id> <name>`、`playlist-clear <id>`、`playlist-delete <id>`、`playlist-sort <id> <added|title|artist|manual> [--desc]`、`playlist-reorder <id> <key>...`、`playlist-download <id> [--wait]`；全部支持 `--json`，CLI 不弹确认。

### B. MCP（stdio JSON-RPC，18 个工具）

工具列表共 18 个：v1.1.0 的 10 个 `search_album`、`get_album`、`download_album`、`search_song`、`download_song`、`search_lyric`、`get_job_status`、`cancel_job`、`get_config`、`set_out_dir`；1.0.0-beta.2 新增 8 个播放列表工具 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（MCP 侧不弹确认；`delete_playlist` 调用前请先向用户确认）。

服务端：`desktop/mcp_server.py`；配置模板见 `agents/`。配置键保持不变：WorkBuddy `kuwo-downloader`，dsh `infinity-music-downloader-mcp`（`serverName: infinity-music-downloader`）。
各工具参数与返回字段详见 [desktop/AGENT.md](desktop/AGENT.md)。

### C. HTTP API

`GET/POST http://127.0.0.1:<port>/api/...`，完整清单见 [agents/HTTP_API.md](agents/HTTP_API.md)。
先 `GET /api/ping` 确认服务（返回 `{"ok":true,"app":"infinity-music-downloader","version":"1.0.0"}`）；若未启动，执行 `python imd.py ping` 自动拉起。

新增/关键端点：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/search/song?keyword=&page=&size=` | 搜索单曲 |
| GET | `/api/search/album?keyword=&page=&size=` | 搜索专辑（`q` 旧参数兼容；`/api/album/search` 保留） |
| GET | `/api/search/lyric?q=&limit=` | 按歌词搜歌名 |
| POST | `/api/job` | 创建任务，`kind: "album" \| "song" \| "songs"`；省略 `kind` 视为 `album` |
| GET | `/api/job?id=<job_id>` | 查询任务（注意是 query 参数 `id`，不是路径段） |
| GET | `/api/jobs` | 最近 12 个任务（跨 Agent 共享） |
| GET | `/api/library` | **本地曲库（v1.2.0，只读）**：递归列出 `out_dir` 内非空音频及同名 `.lrc` 状态；不创建任务 |
| GET / HEAD | `/api/audio?path=<相对路径>` | **本地音频流（v1.2.0，只读）**：Range（206/416、`Accept-Ranges`、`Content-Range`），按扩展名返回 `Content-Type`；`path` 必须为 `out_dir` 内相对路径，拒绝 `..`、绝对路径/盘符/UNC、符号链接逃逸与非音频扩展名 |
| GET / HEAD | `/api/cover?path=<相对路径>` 或 `?rid=<rid>&name=&artist=` | **专辑封面（1.0.0-beta.2 增量）**：本地曲库/播放列表封面——同目录封面图 → 音频内嵌封面（ID3v2 APIC / FLAC PICTURE / MP4 covr）→ kuwo 搜索封面并缓存到 `desktop/cover_cache/`（运行期数据）；仅允许 out_dir 内音频路径、仅下载 kuwo 域名图片；无封面 404；`/api/library` 的 track 带 `cover` URL |
| GET | `/api/lyric?path=<相对路径>` | **本地同名歌词（v1.2.0，只读）**：传音频相对路径或同名 `.lrc` 路径；有则 200 `text/plain; charset=utf-8`，无则 200 空串；路径安全同上 |
| GET / HEAD | `/api/stream?rid=<rid>&quality=mp3_128` | **在线试听代理（v1.3.0，只读流）**：`quality` 默认 `mp3_128`，允许 `mp3_320`/`flac`；Range 200/206/416/HEAD；后端代理上游音频流，**不落盘、不建 Job、不缓存、不改任务队列、不暴露上游直链**；上游失败 502 JSON，参数错误 400 JSON |
| GET | `/api/lyric?rid=<rid>` | **在线歌词（v1.3.0，只读）**：`kuwo.get_lyric` 返回 LRC（200 `text/plain; charset=utf-8`）；无歌词 200 空串；缺 rid 400、上游失败 502；同时传 `rid` 与 `path` 时优先 `rid` |
| GET | `/api/assistant/config` | **AI 助手配置（v1.4.0）**：`{ok, configured, base_url, model, has_key}`（**不含 api_key**；`configured = base_url && model && has_key`） |
| POST | `/api/assistant/config` | **保存 AI 助手配置**：`{base_url?, api_key?, model?, clear_key?}`；`api_key` 省略/空串保留原 key、`clear_key:true` 清空；非法 `base_url`（非 http/https）→ 400；成功返回同 GET；不破坏 `out_dir`/`port` |
| POST | `/api/assistant/chat` | **AI 对话（SSE `text/event-stream`）**：body `{id, message}`；事件 `delta`/`tool_call`/`tool_result`/`emotion`/`done`/`error`（1.0.0-beta.2 新增第 7 类 `confirm`；JSON 顶层 `type`+`seq` 自增，`done`/`error` 后关流）；未配置 400 `NOT_CONFIGURED`、同 id 并发 409 `BUSY`、非法 id/空消息/超 4000 字 → 400 |
| POST | `/api/assistant/reset` | **清空服务端内存会话历史**：`{id}` → `{ok:true}`（id 不存在也 ok；服务重启丢历史可接受） |
| POST | `/api/assistant/models` | **拉取上游模型列表（可选）**：`{}` → 用已保存配置 `GET {base_url}/models`，只透传 `{id, owned_by?, tool_call?}`；失败 502（脱敏）；不改配置 |
| POST | `/api/assistant/confirm` | **AI 确认应答（1.0.0-beta.2）**：`{id, confirm_id, approve:true\|false}` → `{ok:true, accepted:true}`；`confirm_id` 不存在/已过期/已应答或 `id` 与登记会话不符 → 404 `确认已失效或不存在`；`approve` 非布尔或缺失 → 400 |
| GET | `/api/playlists` | **播放列表摘要（1.0.0-beta.2）**：`{ok, count, playlists:[{id,name,count,downloaded,pending,downloading,missing,created_at,updated_at,sort}]}`（按 created_at 倒序，不含 items） |
| POST | `/api/playlists` | 新建播放列表 `{name}` → `{ok, playlist}`；名称 1–40 字、≤50 个列表，非法 400 |
| GET | `/api/playlist?id=<id>` | **播放列表详情**：含 `items[]`（`key,rid,path,name,artist,album,duration,has_lossless,state,added_at,source`）与四态计数；不存在 404 |
| POST | `/api/playlist/rename` | 改名 `{id, name}` → `{ok, playlist}` |
| POST | `/api/playlist/delete` | 删除列表 `{id}` → `{ok:true}`（**不删任何本地音频文件**） |
| POST | `/api/playlist/add` | 加歌 `{id, items:[…]}` → `{ok, added, skipped, playlist}`；同列表 key 去重；`path` 必须在曲库内；≤500 首/列表 |
| POST | `/api/playlist/remove` | 移出 `{id, keys:[…]}` → `{ok, removed, count}` |
| POST | `/api/playlist/clear` | 清空条目 `{id}` → `{ok, removed}`（保留列表与 sort） |
| POST | `/api/playlist/sort` | 排序 `{id, mode:"added"\|"title"\|"artist"\|"manual", dir?}` → `{ok, playlist}`（立即落到 items 并落盘） |
| POST | `/api/playlist/reorder` | 手动顺序 `{id, keys:[…]}`（必须为全部 key 的排列，否则 400）→ `{ok:true}`，`sort={mode:"manual",dir:"asc"}` |
| POST | `/api/playlist/download` | 整列表待下载 → **1 个 `kind:"songs"` Job**（文件夹=列表名，无 20 首上限）→ `{ok, job, queued, skipped}`；无待下载 400；BUSY 409 |

`POST /api/job` 的 `kind: "song"` / `"songs"` / `"album"` 请求体与任务快照字段（新增 `kind`、`title`）见 [docs/产品重定位接口契约.md](docs/产品重定位接口契约.md) 与 [agents/HTTP_API.md](agents/HTTP_API.md)。

> 本地三个端点只读取 `out_dir` 内文件；`/api/stream` 与 `/api/lyric?rid=` 由后端解析并代理在线音频/歌词，供前端/其他客户端流式播放与同步歌词。**全部不创建任务、不触发下载、不修改文件**；在线试听不落盘、不建 Job、不改任务队列、不暴露上游直链。试听面板的「下载此曲」是显式用户动作（走现有单曲下载入口），与试听/下载队列解耦。当前契约以 [docs/播放器升级接口契约-v1.3.md](docs/播放器升级接口契约-v1.3.md) 为准（v1.2 本地端点历史契约见 [docs/播放器接口契约.md](docs/播放器接口契约.md)），双端约定见 `core/CONTRACT.md`。

> **播放列表（1.0.0-beta.2）**：条目四态按优先级实时计算 —— `downloading`（有 `queued/running` 活跃任务同 rid 且 item 状态 ∈ `pending/resolving/downloading`）→ `downloaded`（`path` 在曲库）→ `missing`（`path` 非空但不在曲库）→ `pending`（其余）。数据存 `desktop/playlists.json`（运行期，不随仓库）；接口字段、错误码与 curl 示例见 [agents/HTTP_API.md](agents/HTTP_API.md) 第 6 节，`confirm` 事件见第 7 节。

## 3. 多 Agent 协作规则

1. **启动前先发现**：调用前先 `ping` / `ensure_server`，不要假设固定端口，也不要重复启动多个后端。
2. **共享配置**：下载目录统一通过 `POST /api/config` 或 `imd.py set-dir` 修改；不要在 A Agent 改目录的同时由 B Agent 直接写文件。
3. **任务可交叉管理**：任何 Agent 可用 `/api/jobs` 看到全部任务（含单曲/多曲/专辑），并可 `cancel` 别的 Agent 启动的任务；执行取消前建议先报出 `job_id`、`title` 与曲目数。
4. **目录选择框**：`POST /api/browse-folder` 会在服务进程弹出 Windows 原生对话框，仅适合有桌面交互的用户会话；无人值守的 Agent 不要调用，改用 `set-dir` 指定绝对路径。
5. **长任务**：`--wait` 会阻塞直到完成；建议先非阻塞创建任务拿到 `job_id`，再轮询 `GET /api/job?id=<job_id>` 汇报进度（1–2 秒间隔）。
6. **并发编辑互斥**：不限制按模块分工，任何 Agent 都可以改任意目录；唯一硬约束是**同一时刻不得有两个 Agent 写同一个文件**。动手前先确认目标文件无人正在编辑，完成后说明改动了哪些文件。
7. **状态共享而非复制**：不要另起端口或第二套任务队列；CLI/MCP 都会自动发现/拉起同一个服务。
8. **交付留痕（项目总进度）**：任何 Agent 每完成一次交付（改代码 / 写文档 / 调研定案），都要在 `docs/项目总进度.md` 的 §1「按日操作流水」最新日期下面**追加一条**（没有当天小节就新建 `### YYYY-MM-DD`），写清「改了什么 / 验证结果 / 未完成或跳过项」；发新版本时同步在 §2「版本时间线」加一行、§3「功能清单」改状态、§0「当前状态速览」更新。**只追加/更新状态，不重写别人写的历史**；追加前先读该文件的对应日期段与 §0，避免覆盖其他 Agent 刚写的内容（遵循第 6 条，同一时刻不双写）。

## 4. 开发与修改规范

- 下载协议与解析在 `desktop/kuwo.py`（含 `search_music()`、`search_album()`、`search_lyric()`、`get_lyric()`、`get_download_url()`、`resolve_track_url()` 等），自定义 DES 在 `desktop/kuwo_des.py`；HTTP 层与任务引擎在 `desktop/server.py`；网页在 `desktop/web/index.html`（单文件）。
- **播放与试听（v1.3.0）**：前端在 `desktop/web/index.html`，唯一播放内核为原生 `<audio>`，由 `PlayerController` 封装 `load/play/pause/next/prev/seek/setVolume/getState/onEvent`，配自绘底部迷你栏与可展开大播放面板；歌词由本地 vendored **`lrc-file-parser` v2.5.0（MIT）** 解析，位于 `desktop/web/vendor/lrc-file-parser/`（`lrc-file-parser.min.js`、`LICENSE`）；第三方来源与许可见 `desktop/web/vendor/THIRD_PARTY_NOTICES.md`（仅列当前组件）。**不得**再引入 APlayer 或 `desktop/web/vendor/aplayer/`；不得改为运行时 CDN，不得删除压缩文件头部许可注释。后端 `server.py` 提供只读 `/api/library`、`/api/audio`、`/api/lyric?path=`（本地）与 `/api/stream`、`/api/lyric?rid=`（在线试听），并在 `/api/agent/guide` 登记 `endpoints` 与 `player` 对象（含 `stream`、`online_lyric`、`online_qualities`）。
- **AI 助手对话框（v1.4.0）**：前端在 `desktop/web/index.html`（顶栏 `#btnAssistant` → 右侧抽屉 `#assistantPanel`：左 `[data-role="mascot-stage"]` 占位槽 + 右聊天区）；聊天 UI 使用本地 vendored **`deep-chat` v2.5.1（MIT，`desktop/web/vendor/deep-chat/deepChat.bundle.js` 386,971 B，sha256 `6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84`）**，通过 `connect = {stream:true, handler}` 适配器消费 `/api/assistant/chat` 的 SSE；**不启用** `directConnection`/`webModel`/`demo`，禁用附件/图片/相机/麦克风/语音，`remarkable` 关闭 HTML；不得改为运行时 CDN。后端 `server.py` 仅标准库（`urllib.request`）：`/api/assistant/{config,chat,reset,models,confirm}` + 14 个工具（v1.4.0 的 6 个 `search_music`/`search_album`/`search_lyric`/`download_song`/`download_album`/`get_job_status` + 1.0.0-beta.2 的 8 个播放列表工具 `list_playlists`/`get_playlist`/`create_playlist`/`add_to_playlist`/`remove_from_playlist`/`rename_playlist`/`delete_playlist`/`download_playlist`；内部直接调用 server 现有函数，不嵌套请求自己），系统提示词中文内置，情绪标签 `<mood>xx</mood>` 后端逐字符状态机剥离转 `emotion` 事件；会话历史进程内 `dict`（≤40 条、~60k 字、30 分钟 TTL、最多 32 会话 LRU）；`/api/agent/guide` 登记 `assistant` 对象与端点。看板娘**渲染器**：`desktop/web/mascot/mascot_bus.js`（`window.IMDMascot` + `resolveCue` + `window.__imdMascot`，不改）+ `desktop/web/mascot/renderer_placeholder.js`（占位回落）+ `desktop/web/mascot/renderer_art.js`（`id:'art'`，定稿美术 `ui-v2/assets/mascot_stage.png` + 徽章，2026-12-27 UI v2 落地），按 `docs/对话框与看板娘预留契约.md`（v1.3）；现有搜索/下载流程只追加 emit；**不改 `design/mascot/**`，不引入 Live2D/pixi/cubism；看板娘 stage 与 `mascot/*.js` 仍禁 `<canvas>`**（唯一例外：`index.html` 里 `.app` 直接子级的背景流体 `<canvas class="fluid">`，见契约 §13）。
- **播放列表（1.0.0-beta.2）**：数据层 `desktop/playlists.py`（`server.py` import；`desktop/install.py` 的 `APP_FILES` 已含 `playlists.py`），文件 `desktop/playlists.json`（`APP_DIR`，与 `config.json` 同目录；**运行期数据，不随仓库**），`{"version":1,"playlists":[...]}`；`PLAYLISTS_LOCK` 锁内读改写 + 临时文件 `os.replace` 原子写，JSON 损坏改名 `playlists.json.bad-<ts>` 按空数据继续。上限 ≤50 列表 / ≤500 首列表 / 名称 1–40 字（可重名、可空列表）；去重 key：有 `rid` 用 `rid`，无 `rid` 用 `local:<path>`。四态 `downloaded`/`downloading`/`pending`/`missing` 每次读详情实时计算（不落盘）：`downloading` → `downloaded` → `missing` → `pending`。下载完成后 `_reconcile_playlist_items()` 按 Job item（`done`/`skipped` 且 `path`/`rid` 非空）回写相对 `path`（每次播放列表读写接口前 + `_prune_jobs()` 之前调用）。`POST /api/playlist/download` 建 **1 个 `kind:"songs"` Job**（`collection.name`=列表名，`quality:"auto"`、`lyric:true`、`overwrite:false`），**不设 20 首上限**（`download_song`/`download_album` 的 20 首上限不变）；`POST /api/job` `kind:"song"` 仍用于点 `pending` 行单曲下单。AI 需确认工具（SSE `confirm` + `POST /api/assistant/confirm`）：`remove_from_playlist`（`all:true` 清空）、`delete_playlist`、`download_playlist`。MCP 8 个同名工具（10 → 18，不弹确认）；CLI `playlist-*` 子命令。**永不删除本地音频文件**；**已知边界：播放列表数据在 `desktop/playlists.json`（运行期，不随仓库）**；不做 m3u 导出 / 封面 / 合并 / 云同步。**界面补充**：列表内 `pending`/`downloading`/`missing` 且带 `rid` 的行有「试听」（`data-pl-act="preview"`）与工具栏「▶ 试听全部」（`#plPreviewAll`，已下载→本地、未下载→在线流，不落盘不建 Job）；大播放面板 `#btnPanelPlaylists` / 迷你栏 `#btnPlayerPlaylists` 打开 `#playerPlaylistPanel` 查看并调整当前列表（`#pplSelect` 切换、`.ppl-row` 行、`↑↓` 调序并同步播放队列、移出、`#pplOpenFull`），来自播放列表时大面板显示 `#panelPlaylistChip`。**封面（增量）**：`desktop/covers.py`（`install.py` 的 `APP_FILES` 已含 `covers.py`）解析顺序＝同目录 sidecar 图 → 音频内嵌（ID3v2 APIC / FLAC PICTURE / MP4 covr）→ kuwo 搜索封面（仅 kuwo 域名）并缓存到 `desktop/cover_cache/`（运行期数据，不入库、不进安装包）；`GET /api/cover?path=<相对路径>` / `?rid=<rid>&name=&artist=`；`/api/library` track 带 `cover` URL；播放列表行 `.pl-thumb`、本地曲库行 `.lib-thumb`、播放器 `#playerCover`/`#playerBigCover` 显示封面（失败回退 ♪）。
- **播放与试听边界**：本地播放只播放 `out_dir` 内已存在的本地音频；在线试听只播放搜索/专辑/歌词结果对应的音频流，由 `/api/stream` 后端代理，**不落盘、不建 Job、不改任务队列、不缓存、不暴露上游直链**；不做「下载完成自动加入播放列表」联动。试听面板的「下载此曲」是显式用户动作，走现有单曲下载入口，不自动加入播放列表、不自动切换播放。接口与行为以 [docs/播放器升级接口契约-v1.3.md](docs/播放器升级接口契约-v1.3.md) 为准；双端契约见 `core/CONTRACT.md`；**v1.3.0 无头 Chromium 自测 26/26 与真实 WebView2 独立窗口（159.0.4402.78，1184×781）50/50 检查均通过**（0 exception / 0 console error / 0 warning / 0 unhandled rejection，15 次预期 `ERR_ABORTED`；`engine==='native'`、`audioElements=1`、无 APlayer；本地 MP3/FLAC、206 seek、音量、歌词高亮/点击跳转；在线 `228908` 3.13s 起播且不建 Job/不落盘、`/api/jobs` 0→0、`out_dir` 6→6 不变、`/api/library` 3 首；专辑预览队列 11、歌词预览队列 10；390px 无溢出；刷新无残留）；**边界**：真实窗口未点击「下载此曲」（仅确认显示；显式点击逻辑由前端 mock 验证），在线试听仅约 3 秒，**Android 真机与打包产物离线验证仍待后续**。完整结果见 `docs/验收记录-v1.3.0.md`；v1.2.0 APlayer 历史见 `docs/验收记录-v1.2.0.md`。
- 修改音质降级、无效文件判定（`bitrate < 16` 视为占位音频）、序号保留（`no/track`）等逻辑时，保持桌面网页与 Agent 接口一致。
- 新增对外能力时同步更新：`desktop/mcp_server.py` 工具列表、`server.py` 的 `/api/agent/guide`、`desktop/kwdl.py`、`agents/HTTP_API.md`、`AGENTS.md`、`desktop/AGENT.md`；播放器相关改动同时同步 `docs/播放器升级接口契约-v1.3.md`、`docs/播放器接口契约.md`、`docs/决策记录.md`、`docs/最终打包计划.md`、`android/README.md` 与 `desktop/web/vendor/THIRD_PARTY_NOTICES.md`。
- 核心下载/代理逻辑仅依赖 Python 标准库；`desktop/launcher.py` 是唯一的桌面窗口可选依赖（pywebview + WebView2），加载失败自动回退浏览器，不得让核心服务依赖它。
- 开发态验收独立窗口：`python desktop/server.py --desktop` 或 `python imd.py serve --desktop`；窗口关闭会顺带关闭本次启动的服务实例。
- 双端协议一致性以 `core/vectors.json` 为准；Kotlin 移植 DES 后须通过该向量校验。接口与输出约定见 `docs/产品重定位接口契约.md`、`docs/播放器升级接口契约-v1.3.md`。
- 安装脚本 `desktop/install.py`：快捷方式 `Infinity Music Downloader.lnk`、默认安装目录 `F:\Apps\InfinityMusicDownloader`（依次回退 E/D/用户目录）、`MCP_KEY = "kuwo-downloader"`（历史兼容键名，不得改）、版本 `1.0.0`。`desktop/uninstall.py` 同步。
- **安装目录必须随时跟进（用户约定）**：本机桌面/开始菜单快捷方式实际启动的是安装目录 **`F:\Apps\InfinityMusicDownloader`**（当前 `1.0.0` 正式版；桌面/开始菜单快捷方式已指向该目录的冻结 exe `InfinityMusicDownloader.exe`，数据在 `%APPDATA%\InfinityMusicDownloader`；源码版文件仍同步于该目录作回退）。**每次改完仓库源码并完成验证后，都要立即同步到安装目录**：`python desktop/install.py --no-mcp --no-shortcut --no-launch`（若安装目录有服务在跑，改完 `server.py`/`index.html` 后需重启服务生效）；同步后核对 `F:\Apps\InfinityMusicDownloader\install_info.json` 的 `version` 与 `server.py` 的 `APP_VERSION` 一致，不要只改仓库不更新安装端。安装端 `config.json` 含本机 `assistant` 配置（Magpie 网关：`base_url=http://127.0.0.1:3425/v1`、`api_key=magpie`、`model=auto/deepseek-v4.1-flash`），同步时不得覆盖或清空该文件。
- 打包（PyInstaller）时 `desktop.spec` 必须把 `desktop/web/vendor/`（含 `lrc-file-parser/lrc-file-parser.min.js`、`lrc-file-parser/LICENSE` 与 `THIRD_PARTY_NOTICES.md`，**不含 APlayer**）随 `web/index.html` 一并打进包内，资源路径兼容 `sys._MEIPASS`，离线运行不访问 CDN；详见 [docs/最终打包计划.md](docs/最终打包计划.md)。
- **UI v2 落地（2026-12-27 起，看板 `ui-delivery-release`）**：设计成果（⑥ v2，`design/mascot/06_ui/` 19 屏）接入 `desktop/web/`。新资产一律放 `desktop/web/ui-v2/`（tokens/glass/fluid/ui-v2.css/ui-v2.js/icons/assets/vendor/liquid-glass），**不建 `desktop/web/assets/`**（契约测试禁止）；`server.py` 新增只读 `/ui-v2/<rel>` 静态路由（复用 VENDOR_MIME 白名单 + 防穿越）。`index.html` 设 `data-theme="dark" data-glass="standard" data-flow="on"`；宽 ≥900 侧边栏 / 窄 <900 顶栏胶囊 + 菜单；外观设置存 `localStorage['imd.ui.v2']`（不写 config.json）。保留全部既有 ID/类名/事件与业务 JS 数据流；顶部 4 个旧导航按钮在 v2 布局隐藏但仍可被侧栏调用。`install.py` 的 APP_FILES 必须含 `web/mascot/renderer_art.js` 与 `web/ui-v2/` 整目录；PyInstaller spec 必须随包 `desktop/web/ui-v2/`。落地映射与偏差见 `docs/设计落地对照表.md`。**2026-12-27 已落地并已同步安装目录、已打包**（版本仍 `1.0.0-beta.2`，未 git commit/tag/push）：无头 Chrome 32/32、真实 WebView2 22/22、冻结 exe 25/25、便携 zip 解压 25/25、冻结 WebView2 9/9、单测 161/161。打包产物 `dist/InfinityMusicDownloader.exe`（18,545,903 B，sha256 `20c5f3ab…a042d2`）+ `dist/InfinityMusicDownloader-portable.zip`（18,324,368 B，sha256 `45a16b7c…b4c`）；详见 `docs/发布说明-UI-v2.md`。冻结打包注意：`desktop.spec` datas 含 web/index.html、web/vendor、web/mascot、web/ui-v2；`runtime_tmpdir="."`（本机火绒拦截系统 TEMP 建 onefile 解压目录，默认 onefile 连 hello 都失败）；便携包须随带 `desktop/InfinityMusicDownloader.exe.config`（`loadFromRemoteSources`，否则冻结态 pythonnet 报 Failed to resolve Python.Runtime.Loader.Initialize）与 `启动.bat`（先 `cd /d "%~dp0"` 再启动，保证 cwd=exe 目录）；冻结时 web 从 `sys._MEIPASS/web` 读，运行数据 `DATA_DIR` = `%APPDATA%/InfinityMusicDownloader`（OSError 回退 exe 目录，`playlist_store.PLAYLISTS_PATH` / `covers.COVER_CACHE_DIR` 已同步），冻结 exe 无参数默认 `--desktop`。

- **1.0.0 正式版与一键安装器（2026-12-27）**：版本号统一 `1.0.0`（server/mcp/install/页脚）；A2 图标 `icon_app_A`、A3 `config_store.py` 默认质量、A4「下载与保存设置」弹窗、C 退出修复已含。产物在 `dist/`：`InfinityMusicDownloader.exe`（19,052,140 B）、`InfinityMusicDownloader-portable.zip`（18,842,638 B）、`InfinityMusicDownloader-Setup-1.0.0.exe`（30,010,387 B，一键安装/升级，tkinter GUI 或 `--silent --target <dir> [--no-shortcut] [--no-launch]`），校验 `dist/SHA256SUMS.txt`。安装器 `installer/oneclick.py` + `installer/oneclick.spec`（载荷在 `installer/payload/`）：停旧空闲服务（有活动任务拒绝）、备份 `backups\upgrade-*`、复制 exe/exe.config/icon/notices、保留/初始化 config、**迁移源码版 `config.json`/`playlists.json` 到 `%APPDATA%\InfinityMusicDownloader`（目标已有不覆盖）**、桌面+开始菜单快捷方式指向冻结 exe（WorkDir=安装目录、Icon=`icon_app_A.ico,0`）、写 `install_info.json`（version=1.0.0, edition=installer-exe）、启动。冻结版 `DATA_DIR=%APPDATA%\InfinityMusicDownloader`，源码版 `desktop/`；本机已真实安装到 `F:\Apps\InfinityMusicDownloader` 并运行在 8766（`/api/ping`=1.0.0）。未签名、未 git commit/tag。证据 `task-progress/release-100/`。

## 5. 常见排错

| 现象 | 处理 |
|---|---|
| 端口不是 8765 | 读 `desktop/config.json` 的 `port`，或用 `imd.py ping --json` 自动发现 |
| 创建任务返回 `BUSY`（HTTP 409） | 已有任务在跑；先 `jobs` 查看，等待完成或 `cancel <job_id>` 后重试 |
| 下载到的 mp3 很小且无法播放 | 无效 rid 返回的占位音频，`bitrate < 16` 已被拦截，换 rid 重试 |
| 歌词搜歌没有结果 | 换更完整的一行歌词，或补充歌名/歌手提示；空输入会返回明确错误 |
| 本地曲库为空 | 先确认已有音频下载到当前 `out_dir`（默认 `E:\Music\InfinityMusicDownloader`），扩展名为 `mp3/flac/m4a/ogg/wav/aac` 且文件非空；点曲库「刷新」；改过下载目录后重新打开曲库 |
| 本地播放报 400 / 404 | `path` 必须是 `out_dir` 内的**相对路径**（推荐 `/` 分隔）；`..`、绝对路径、盘符、UNC、指向 `out_dir` 外的符号链接与非音频扩展名一律 400；文件不存在或不是普通文件为 404。不要传 `E:\...` 绝对路径 |
| 拖动进度条无法 seek | 本地 `/api/audio` 与在线 `/api/stream` 都支持 Range：正常应返回 `206`、`Content-Range`、`Accept-Ranges: bytes`；越界/多段 Range 返回 `416`。若旧服务实例未重启，重启到 v1.3.0 后再试 |
| 在线试听没声音 / 报错 | 先确认服务为 v1.3.0 且 `/api/stream?rid=<rid>&quality=mp3_128` 可访问；`quality` 仅允许 `mp3_128`/`mp3_320`/`flac`（其他 400）；解析失败/上游连接失败/上游非 200/206/416 → 502 JSON（如「无法解析试听地址（可能无版权或需付费）」）；错误信息不暴露上游直链。可换音质或换曲目重试；试听不会自动下载 |
| 试听之后没有文件 / 没有任务 | 正常：在线试听不落盘、不建 Job、不改 `/api/jobs`；需要保存请显式点播放面板「下载此曲」或结果行下载按钮（创建单曲下载任务） |
| 试听后下载队列/播放列表被自动改动 | 正常行为是**不自动联动**：试听不创建任务；「下载此曲」不自动加入播放列表、不自动切换播放；下载完成也不会自动加入播放队列。如发现自动入队/自动下载请报缺陷 |
| FLAC 无法播放 | v1.3.0 使用原生 `<audio>` 解码（不再有 APlayer 格式白名单）；FLAC 依赖较新的 WebView2/Chromium。**无头 Chromium 与真实 WebView2 独立窗口（159.0.4402.78）均已实测本地 FLAC 可播、206 seek、歌词同步**（WebView2 50/50 检查通过，详见 [docs/验收记录-v1.3.0.md](docs/验收记录-v1.3.0.md)）。若其他机器无法解码，先确认 WebView2 Runtime 为较新版本或改用 MP3；在线试听可改用 `quality=mp3_128`/`mp3_320`；界面会显示可见错误。v1.2.0 历史见 [docs/验收记录-v1.2.0.md](docs/验收记录-v1.2.0.md)；Android 真机/模拟器尚待验证 |
| 歌词不显示或不同步 | 本地歌词需与音频同目录、同主名（如 `03 晴天 - 周杰伦.lrc` 对应 `.flac`/`.mp3`），UTF-8 编码；在线歌词走 `/api/lyric?rid=`。无歌词/空串时界面显示「暂无歌词」。歌词由 `lrc-file-parser` 随 `audio.currentTime` 高亮，可点击歌词行跳转；若旧缓存仍加载 APlayer 资源，重启到 v1.3.0 并强制刷新 |
| 目录选择框打不开 | 必须在交互式桌面会话中调用；Agent 后台会话改用 `set-dir` |
| 服务重启后任务消失 | 任务内存队列不持久化，请重新提交（已下载文件仍在磁盘，默认跳过已存在） |
| 提示旧版本仍在执行任务 | 等旧任务完成或取消并退出旧版后再启动新版；新版不会与旧实例同时起两个后端 |
| AI 助手面板显示「填写你自己的 OpenAI 兼容 API」 | 首次使用需在设置层填写 Base URL（以 `/v1` 结尾的自备 OpenAI 兼容地址，例如本机 Magpie 网关 `http://127.0.0.1:3425/v1`）、API Key 与模型名并保存；也可 `POST /api/assistant/config`。API Key 只存本机 `config.json`，页面只显示 `has_key` |
| AI 助手回复报 AUTH / RATE_LIMIT / UPSTREAM / TIMEOUT | 上游 401/403 → 检查 API Key；429 → 稍后再试；UPSTREAM/TIMEOUT → 检查 Base URL、网络与模型名（换 `tool_call:true` 的模型）；错误信息已脱敏（不含 key/直链/路径）。未配置时 `POST /api/assistant/chat` 返回 400 `NOT_CONFIGURED`；同会话并发返回 409 `BUSY`；工具轮数超限返回 `error{code:"TOO_MANY_ROUNDS"}` |
| 对话框打不开 / 空白 | 确认服务为 1.0.0-beta.2 且 `desktop/web/vendor/deep-chat/deepChat.bundle.js` 存在（sha256 见 `vendor/deep-chat/README.md`）；浏览器控制台查看 `customElements.get('deep-chat')`；离线加载，不应有外部 CDN 请求 |
| 播放列表状态显示「文件已移除」 | 条目的 `path` 不在当前曲库（文件被移走/删了）→ `missing`；有 `rid` 可点「重下」（`POST /api/job` `kind:"song"`）或「下载全部」；播放列表接口只返回相对 `out_dir` 的 `path` |
| 播放列表「下载全部」返回 400 / 409 | 无待下载 → 400「没有待下载的曲目」；已有任务在跑 → 409 `BUSY`（等完成或先取消）。`downloaded`/`downloading`/`missing` 与纯本地条目会自动跳过 |
| AI 助手删列表 / 清空 / 批量下载没反应 | 需确认工具先发 SSE `confirm` 事件，等用户点「确认」（`POST /api/assistant/confirm {id, confirm_id, approve:true\|false}`）；60 秒超时按取消。`tool_result{cancelled:true}` 是用户取消/超时（**不算 error cue，不要重试**） |
| 播放列表数据在哪 / 会不会进仓库 | `desktop/playlists.json`（`APP_DIR`，与 `config.json` 同目录），**运行期数据，不随仓库、不进安装包**；删列表/清空/移除不删任何本地音频文件 |
| 启动失败/服务未响应 | 双击桌面「Infinity Music Downloader」或 `<安装目录>\启动.bat`；日志见 `<安装目录>\logs\` |
