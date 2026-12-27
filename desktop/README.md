# Infinity Music Downloader（无限音乐下载器）· Windows 桌面端

通用的本地音乐下载、播放与试听工具：**搜索并下载单曲、搜索并下载专辑、按歌词搜歌名、下载管理与配置、播放与试听、播放列表**。界面是一个本地网页（只监听 `127.0.0.1`），默认在独立桌面窗口中打开（pywebview + WebView2，缺失时自动回退默认浏览器）；同时也是**对 Agent 友好**的工具——WorkBuddy、Codex、dsh 或其他 Agent 可通过 MCP / CLI / HTTP API 直接驱动搜索、下载并查询进度。

v1.3.0 起，界面同时支持：**本地曲库播放**（`out_dir` 中已下载的 MP3/FLAC 等音频）与**在线试听**（单曲/专辑/歌词结果行内「试听」，经后端代理流式播放，不落盘、不建下载任务）。播放内核为原生 `<audio>` + `PlayerController` + 自绘迷你栏/大播放面板，歌词由本地 vendored `lrc-file-parser` v2.5.0 驱动。

**v1.0.0 正式版**（2026-12-27）包含 **播放列表**（1.0.0-beta.2 引入）：顶栏「播放列表」→ 独立面板（左列表 / 右条目 + 排序抽屉 `#plSortDrawer`），条目四态（已下载 / 下载中 / 待下载 / 文件已移除），混合已下载本地曲目与待下载在线曲目；支持建列表、全域「加到列表」、排序（添加时间 / 歌名首字母 / 歌手首字母 / 手动）、「下载全部」把整列表待下载曲目建 1 个 `kind:"songs"` 任务、按列表顺序播放。AI 助手新增 8 个播放列表工具（6 → 14，部分需 `confirm` 确认）、MCP 新增 8 个工具（10 → 18）、CLI 新增 `playlist-*` 子命令；数据存 `desktop/playlists.json`（运行期数据，不入库）。v1.0.0-beta.1（对应内部迭代 v1.4.0）提供的 **AI 助手对话框** 仍可用：顶栏「AI 助手」打开右侧抽屉（左看板娘占位槽 + 右聊天区），用户自备 OpenAI 兼容 API（Base URL / API Key / 模型），模型通过 function calling 调用工具（搜歌/搜专辑/搜歌词/下单曲/下专辑/查任务/播放列表），流式回显；聊天 UI 基于本地 vendored **deep-chat v2.5.1（MIT）**，离线加载；API Key 只存本机 `config.json`、永不下发前端。看板娘仍占位（`web/mascot/` 零依赖渲染器）。

> 上游数据来源为酷我音乐公开网络接口（搜索 `search.kuwo.cn` → 专辑详情 `wapi.kuwo.cn` → 直链解析 `nmobi.kuwo.cn/mobi.s` → 下载）。核心逻辑纯 Python 标准库，无需安装任何第三方依赖（独立窗口外壳可选依赖 pywebview + WebView2）。

---

## 一、功能（六类能力：四类检索/下载 + 播放与试听 + 播放列表）

- **音乐搜索与下载**：按歌名/歌手搜索单曲，查看封面、歌名、歌手、专辑、时长与可用音质；支持单曲一键下载，也支持在结果中多选/全选后按所选音质批量下载（`kind: "song"` / `"songs"`）；每行提供「试听」。
- **专辑搜索与下载**：搜索专辑名/歌手，或粘贴专辑链接（如 `https://www.kuwo.cn/album_detail/1293`）、专辑 ID；进入专辑后勾选曲目（默认全选）下载整张专辑或所选曲目（`kind: "album"`）；每首曲目可「试听」。
- **按歌词搜歌名**：输入一段歌词（纯歌词片段、歌词 + 歌名/歌手提示、带引号的句子），返回匹配的歌曲、命中歌词行、歌词片段与匹配度（0–100，降序），可直接试听或下载对应单曲。调研与实现方案见 [docs/歌词搜索调研.md](../docs/歌词搜索调研.md)。
- **下载管理与配置**：统一任务队列，实时显示总进度、每首歌的解析 / 下载 / 完成 / 跳过 / 失败原因与速度；支持取消任务、打开下载文件夹；默认跳过已存在文件，可勾选覆盖；下载目录可通过系统原生文件夹选择框设置，多 Agent 共享同一队列与配置。
- **播放与试听（v1.3.0 升级）**：本地曲库播放 `out_dir` 中已存在的 MP3 / FLAC 等；在线试听单曲/专辑/歌词结果行内「试听」，经 `/api/stream` 后端代理流式播放（默认 `mp3_128`，可选 `mp3_320`/`flac`；不落盘、不建 Job、不暴露上游直链）；支持播放/暂停、进度 seek、上一首/下一首、音量、播放列表、逐行歌词同步与点击歌词行跳转；试听面板可手动「下载此曲」，与下载队列解耦。详见第四节。
- **播放列表（1.0.0-beta.2）**：服务端持久化的命名歌单（`desktop/playlists.json`，运行期数据，不入库），**混合型**：已下载本地曲目与待下载在线曲目共用一个列表；条目四态 `downloaded` / `downloading` / `pending` / `missing`（读详情实时计算，不落盘）；新建 / 改名 / 删除、加歌 / 移除 / 清空、排序（添加时间 / 歌名首字母 / 歌手首字母 / 手动 ↑↓）、「下载全部」把整列表待下载曲目建成 1 个 `kind:"songs"` 任务（文件夹=列表名，无 20 首上限，完成后回写 `path`）、按列表顺序播放 / 追加到队列。AI 助手 8 个新工具（6 → 14）、MCP 8 个新工具（10 → 18）、CLI `playlist-*`；**永不删除任何本地音频文件**。详见第三节 5 与第六节。

> 前四类能力同等重要，在网页界面、CLI、MCP、HTTP API 中均可见；**播放列表（1.0.0-beta.2）**全入口可用（界面 / HTTP / MCP / CLI / AI 助手）；播放与试听、AI 助手对话框是**界面能力**，不新增 MCP 工具或 CLI 命令（v1.4.0 时 MCP 仍 10 个工具）。后端在 v1.2.0 本地只读端点（`/api/library`、`/api/audio`、`/api/lyric?path=`）之外，v1.3.0 新增在线试听代理 `GET|HEAD /api/stream?rid=&quality=` 与 `GET /api/lyric?rid=`，均不创建任务、不写文件、不落盘；v1.4.0 新增 `/api/assistant/{config,chat,reset,models}`（AI 助手配置/SSE 对话/重置会话/模型列表）；1.0.0-beta.2 新增 `/api/playlist*`（播放列表）与 `/api/assistant/confirm`（SSE `confirm` 确认应答），MCP 18 个工具、CLI 新增 `playlist-*` 子命令。

其他约定：

- **音质自动匹配与降级**：下载任务 `auto`（优先 FLAC 无损，逐级降级到 MP3 320K / 128K）、`flac`、`mp3_320`、`mp3_128`；请求 FLAC 但该曲无无损时自动降级为 MP3 并在任务列表标注。
- **歌词**：下载可选同时保存同名 `.lrc`；本地播放与在线试听均可同步显示歌词。
- **断点式重复运行**：默认跳过已存在的音频文件，重复点击不会重复下载；需要重新下载可勾选「覆盖已存在文件」。
- **Agent 接入**：内置 MCP 服务（stdio，18 个工具）、CLI 命令行（`kwdl.py` / 根目录 `imd.py`，支持 `--json` / `--wait`）和本地 HTTP JSON API，三者与网页界面共享同一个任务队列。

## 二、安装

安装脚本（`install.py`）会：

1. 把程序复制到 `F:\Apps\InfinityMusicDownloader`（默认优先 F 盘，不可用时依次尝试 E / D 盘，最后是用户目录）；
2. 在**桌面**和**开始菜单**创建「Infinity Music Downloader」快捷方式（`Infinity Music Downloader.lnk`）；
3. 把 MCP 服务 `kuwo-downloader`（历史兼容键名）合并进 `C:\Users\<你>\.workbuddy\mcp.json`（原文件先备份到安装目录 `backups\`），供 WorkBuddy 等 Agent 调用；**MCP 键名保持不变**；
4. 启动本地服务并打开界面。

```bat
:: 在 desktop 目录双击 安装.bat，或命令行：
python install.py
```

可选参数：`--target "D:\Tools\InfinityMusicDownloader"` 指定安装目录；`--no-shortcut` / `--no-mcp` / `--no-launch` 跳过对应步骤。安装信息写入安装目录 `install_info.json`（版本 1.0.0）

**日常使用**：双击桌面「Infinity Music Downloader」→ 打开独立桌面窗口（缺 WebView2 时在浏览器打开 `http://127.0.0.1:8765/`）。
**卸载**：运行安装目录里的 `卸载.bat`（会删除快捷方式、取消 MCP 注册、关闭服务并删除程序目录；已下载的音乐保留）。

> 从旧版升级：新版使用新的 `APP_ID`、安装目录、快捷方式名与默认下载目录（`E:\Music\InfinityMusicDownloader`）。新版启动时若检测到旧版实例：旧版空闲则先令其退出再启动；旧版仍在下载时新版拒绝启动，避免双后端并存。旧快捷方式/旧安装目录可手动清理，旧下载目录中的音乐不会被移动或删除。
>
> 从 1.0.0-beta.1 升级到 1.0.0-beta.2：`/api/ping` 应返回 `1.0.0-beta.2`。本版新增「播放列表」（`/api/playlist*`、AI 8 个新工具 + SSE `confirm`、MCP 8 个新工具、CLI `playlist-*`）；数据存 `desktop/playlists.json`（运行期数据，不入库、不进安装包），不改 `config.json`/`out_dir`，既有下载与播放行为不变。
>
> 从内部迭代 v1.3.0 升级到 v1.0.0-beta.1（功能对应内部 v1.4.0）：`APP_ID` 不变，请先关闭旧独立窗口/服务进程再启动新版；`/api/ping` 应返回 `1.0.0-beta.1`。本版新增 AI 助手对话框（`/api/assistant/*`，vendored `deep-chat` v2.5.1（MIT））与看板娘占位渲染器 `web/mascot/`；已下载的音乐与 `config.json` 保留（缺 `assistant` 字段自动补空默认值）。
>
> 从 v1.2.0 升级到 v1.3.0：`APP_ID` 不变；v1.3.0 移除了 APlayer 与 `web/vendor/aplayer/`，改为原生 `<audio>` + 自绘 UI + `lrc-file-parser`，并新增在线试听。

## 三、使用（网页界面）

首屏顶部提供 **单曲 / 专辑 / 按歌词搜** 三种搜索模式，右侧可打开下载管理（任务抽屉）；顶栏右侧另有 **「本地曲库」** 入口（带曲目数徽标，首屏也有曲库入口），用于播放已下载到本地的音乐；1.0.0-beta.2 起顶栏还有 **「播放列表」** 入口（`#btnPlaylists` → `#playlistsPanel`）。三种搜索结果行内均提供「试听」按钮，用于在线试听（不落盘、不建下载任务）。

### 1. 单曲

1. 切到「单曲」，输入歌名或「歌手 + 歌名」，回车。
2. 结果展示封面、歌名、歌手、专辑、时长与音质标识；每行有「试听」与下载按钮；可单曲直接下载，也可勾选多首（支持全选）。
3. 选择音质与「歌词 / 覆盖」选项后点「下载所选 (N)」或单曲下载按钮。勾选/批量下载不受「试听」影响。

### 2. 专辑

1. 切到「专辑」，输入专辑名/歌手，或粘贴 `https://www.kuwo.cn/album_detail/1293` 这类链接 / 纯专辑 ID，回车。
2. 在搜索结果里点一张专辑 → 进入专辑页，核对曲目、选择音质、勾选需要的选项。
3. 每首曲目行可点「试听」：以整张专辑曲目为在线播放队列，可在专辑曲目间上一首/下一首；「试听」与勾选/「下载所选」相互独立。
4. 点击「下载所选 (N)」→ 右侧滑出下载任务面板，实时显示进度；下载完成后点「打开下载文件夹」。

### 3. 按歌词搜歌名

1. 切到「按歌词搜」，输入记得的歌词片段，例如 `从前从前有个人爱你很久`；也可以附上歌名/歌手提示，或带引号输入。
2. 结果展示歌名、歌手、专辑、命中歌词行/片段与匹配度；每张结果卡提供「试听」与下载按钮；点下载按钮创建单曲下载任务，点「试听」只流式播放。
3. 没有结果时，尝试更完整的一行歌词或补充歌名/歌手提示；空输入会给出明确提示。

### 4. 下载管理

- 任务抽屉/最近任务列表展示任务标题（单曲 `歌名 - 歌手`、专辑 `专辑名 - 歌手`、多曲合集名）、总进度与逐曲目状态。
- 支持取消当前任务、打开下载目录、查看失败原因；同一时间只运行一个下载任务，完成或取消后才能开始下一个。
- 部分曲目可能因版权/付费限制无法解析下载地址，该曲目标记为「失败」，**不会影响其余曲目继续下载**。
- **在线试听与下载队列解耦**：试听不创建任务、不写文件、不改任务队列；需要保存时显式点「下载此曲」或结果行下载按钮，才会创建单曲下载任务。

**输出结构**（点顶部目录按钮 →「浏览文件夹…」可直接调出系统文件夹选择框，选完即生效；也可手动粘贴路径，默认 `E:\Music\InfinityMusicDownloader`）：

```
E:\Music\InfinityMusicDownloader\
├─ 叶惠美 - 周杰伦\                 # 专辑：保留原曲目序号（只下部分曲目仍保留 03、05…）
│  ├─ 01 以父之名 - 周杰伦.flac
│  ├─ 01 以父之名 - 周杰伦.lrc
│  ├─ 02 懦夫 - 周杰伦.flac
│  ├─ 03 晴天 - 周杰伦.flac
│  └─ ...
├─ 晴天 - 周杰伦\                   # 单曲：固定 01
│  ├─ 01 晴天 - 周杰伦.flac
│  └─ 01 晴天 - 周杰伦.lrc
└─ 单曲合集\                        # 多曲批量：按提交顺序编号 01..N
   ├─ 01 晴天 - 周杰伦.flac
   ├─ 02 七里香 - 周杰伦.flac
   └─ ...
```

- 文件扩展名以服务端实际返回的格式为准；请求 FLAC 但该曲无无损时自动降级为 MP3，并在任务列表标注「已降级」。
- 同名 `.lrc` 与音频一起保存；曲目序号在专辑任务中保留原 `no/track`。
- 同名音频已存在时默认跳过；勾选「覆盖已存在文件」可重下。
- 在线试听不会改变上述输出结构，也不会在 `out_dir` 生成文件。

### 5. 播放列表（1.0.0-beta.2，界面从简）

- **入口**：顶栏「播放列表」（`#btnPlaylists`）→ 独立遮罩面板 `#playlistsPanel`（桌面宽 `min(860px, 96vw)`、`max-height:86vh`，窄屏近全屏；点遮罩 / × / Esc 关闭）。左列：`＋ 新建列表`（名称 1–40 字）与列表项（名称 + 「N 首 · 已下 M」）；右列：列表头（改名 / 清空 / 删除）、工具行「▶ 播放全部」「追加到队列」「下载全部 (N)」「排序」、条目行（序号、歌名 - 歌手、状态徽标、操作）。**删列表 / 清空不会删除已下载的音频文件**。
- **四态**：`已下载`（`downloaded`）/ `下载中`（`downloading`）/ `待下载`（`pending`）/ `文件已移除`（`missing`）。每次读详情实时计算（`downloading` → `downloaded` → `missing` → `pending`）；点 `pending` 行 = 现有 `POST /api/job` `{kind:"song"}` 单曲下单；点 `downloaded` 行按列表顺序从该行起播；`missing` 有 rid 可「重下」。
- **排序抽屉 `#plSortDrawer`**：`添加时间 ↑/↓`、`歌名首字母 ↑/↓`、`歌手首字母 ↑/↓`、`手动` 共 7 项；`manual` 后每行出现 `↑` `↓` 调序（`POST /api/playlist/reorder`）；服务端字典序（casefold），不做拼音。
- **全域加歌**：搜索结果、歌词结果、专辑详情、本地曲库、播放器大面板的 `＋` / 「加到列表」→ 统一 `openAddToPlaylist(item)` 弹层：已有列表逐行或「新建列表并加入」。
- **预览试听**：`pending` / `downloading` / `missing` 且带 `rid` 的行有「试听」按钮（`data-pl-act="preview"`）→ 以列表内全部「未下载且有 rid」条目按列表顺序构建在线试听队列，从该行起播（`/api/stream`，默认 `mp3_128`）；工具栏「▶ 试听全部 (N)」（`#plPreviewAll`）按列表顺序构建混合试听队列（已下载→本地 `/api/audio`，未下载且有 rid→在线 `/api/stream`）。试听不落盘、不建 Job、不改任务队列；点 `pending` 行仍为下载。
- **封面**：播放列表行（`.pl-thumb`）与播放界面浮层行显示小封面缩略图；已下载/本地曲目走 `/api/cover?path=…`（同目录封面图 → 音频内嵌封面 → kuwo 远程兜底并缓存），未下载在线曲目走 `/api/cover?rid=…&name=…&artist=…`；加载失败自动回退 ♪。
- **播放界面内查看 / 调整播放列表**：大播放面板头部「播放列表」（`#btnPanelPlaylists`）与迷你栏「播放列表」（`#btnPlayerPlaylists`）打开浮层 `#playerPlaylistPanel`（`#pplSelect` 选列表、行 `.ppl-row`）：状态徽标、点行播放/试听、`↑` `↓` 调序（`/api/playlist/reorder`，置 manual，并同步当前播放队列顺序、不打断当前曲目）、「移出」（`/api/playlist/remove`，不删本地文件）、「完整面板」（`#pplOpenFull`）打开完整播放列表面板。播放来自播放列表时大面板显示 `#panelPlaylistChip`「播放列表：《…》」，队列浮层来源显示「播放列表《…》」；`window.__imdPlayer` 新增 `playlistOpen/playlistId/playlistName/playerPlaylistId/playerPlaylistItems` 只读诊断字段。
- **数据**：`desktop/playlists.json`（运行期数据，不入库、不随仓库）——`{"version":1,"playlists":[...]}`；≤50 列表、≤500 首/列表、名称 1–40 字（可重名、可空列表）；`PLAYLISTS_LOCK` + 临时文件 `os.replace` 原子写；损坏改名 `playlists.json.bad-<ts>` 后按空数据继续。**永不删除本地音频文件**。
- **批量下载**：`下载全部` → `POST /api/playlist/download` → 1 个 `kind:"songs"` 任务（文件夹=列表名，无 20 首上限，自动跳过已下载 / 下载中 / 文件已移除）；完成后回写条目相对 `path` 变「已下载」。
- **AI 助手**：8 个新工具（6 → 14）；`remove_from_playlist` / `delete_playlist` / `download_playlist` 会先弹确认条（SSE `confirm` → `POST /api/assistant/confirm`，60 秒超时视为取消）。
- **诊断**：`window.__imdPlaylists`（`open/listId/items/sort` 只读快照）；`window.__imdAssistant.pendingConfirm`。

## 四、播放与试听（v1.3.0）

### 1. 两类音源与入口

- **本地曲库**：点界面顶栏右侧 **「本地曲库」**（`#btnLibrary`，带曲目数徽标；首屏入口 `#btnLibraryHero`）打开曲库弹窗；弹窗内提供 `#libRefresh`（刷新）与 `#libPlayAll`（播放全部）；曲库数据来自 `GET /api/library`。曲目行 `.lib-track[data-path]`，单曲播放按钮 `[data-play-path]`；列表展示歌名、歌手、专辑/文件夹、格式标识、大小、是否有歌词；只列出 `out_dir` 中已存在且非空的音频（`mp3/flac/m4a/ogg/wav/aac`），不混入非音频文件，也不读取 `out_dir` 以外路径。点曲目「播放」或「播放全部」→ 以整个本地曲库构建**本地播放队列**（队列 key 形如 `local:<path>`）。
- **在线试听**：单曲结果每行（`.song-row`）、专辑详情每首曲目（`.track-row`）、歌词结果每张卡片（`.lyric-card`）的「试听」按钮 `button[data-preview-rid="<rid>"]`。点击后以当前结果集合构建**在线播放队列**（当前搜索结果页 / 整张专辑 / 全部歌词结果，至少包含被点曲目；队列 key 形如 `online:<rid>:<quality>`），从被点曲目开始播放；正在试听的曲目/按钮加 `.is-current`、`aria-pressed="true"`，所在行加 `.is-previewing`。单曲行同时保留 `[data-dl-song]`、专辑行同时保留勾选框、歌词卡同时保留 `[data-dl-lyric]`；不创建 Job、不写文件、不改任务队列。
- **互斥切换**：同一时刻仅一个音源；点本地曲目切到本地队列，点「试听」切到在线队列；本地/在线队列各自支持上一首/下一首与播放列表（队列内循环）。全页仅一个原生 `<audio id="playerAudio">`。

### 2. 播放控制与自绘界面

- **底部迷你栏**：封面、歌名/歌手、来源标识（「本地」/「在线试听」及音质文案，如「在线试听 · MP3 128K」）、播放/暂停、上一首/下一首、进度条（可点击/拖动 seek，显示当前/总时长）、音量/静音、曲库、展开大面板、播放列表、停止（`#btnPlayerStop`，停止播放并收起播放器）。稳定元素：`#playerDock`、`#btnPlayerPrev`、`#btnPlayerToggle`、`#btnPlayerNext`、`#playerProgress`（range 0..1000）、`#playerVolume`（range 0..100）、`#btnPlayerMute`、`#btnPlayerLibrary`、`#btnPlayerList`、`#btnPlayerExpand`、`#btnPlayerStop`；错误条 `#playerAlert`/`#playerAlertText`/`#btnPlayerRetry`/`#btnPlayerAlertClose`；队列浮层 `#playerQueuePanel`（行 `.queue-item[data-queue-index]`，当前 `.is-current`）。封面 `<img>` 为 `#playerCover`（迷你栏）/ `#playerBigCover`（大面板）。
- **封面来源**：`GET /api/cover?path=<相对路径>`（本地曲目：同目录 `cover/folder/front/album/封面` 或 `<stem>` 图片 → 内嵌 ID3v2 APIC / FLAC PICTURE / MP4 covr → kuwo 搜索封面并缓存）或 `GET /api/cover?rid=<rid>&name=&artist=`（在线/播放列表曲目）；仅允许 out_dir 内音频路径，仅下载 kuwo 域名的图片；无封面 404（前端回退 ♪）。缓存目录 `desktop/cover_cache/`（运行期数据，不入库、不进安装包）。`/api/library` 每条 track 带 `cover` URL。
- **可展开大播放面板**（`#playerPanel`，全屏浮层，`z-index:108`；`#btnPlayerExpand` 打开，`#btnPanelClose` 或 Esc 关闭）：大封面/黑胶视觉、歌名/歌手/专辑、来源、进度与时间、播放/暂停/上下曲、音量/静音、逐行滚动歌词、播放列表与「下载此曲」。头部 `#btnPanelList`、`#btnPanelLibrary`；控件 `#btnPanelPrev`/`#btnPanelToggle`/`#btnPanelNext`/`#btnPanelMute`/`#playerBigProgress`/`#playerBigVolume`；`#panelQualityNote` 在线时显示「在线流式试听（MP3 128K）· 不落盘、不建任务」（按实际音质显示）。面板为后续黑胶/逐行动效留 CSS 变量与动效插槽，窄屏（390px）可用、无横向溢出。
- **内核与封装**：原生 `<audio>` 是唯一播放内核；`PlayerController` 统一封装 `load / play / pause / next / prev / seek / setVolume / getState / onEvent`，UI 只调用该层。切歌/快速切歌/seek/关闭窗口会处理 `audio.play()` Promise rejection（`AbortError` 等静默忽略，`NotAllowedError` 给出提示，不留未捕获异常）；收起/刷新/销毁时停止播放并清理 `src`，不留孤儿 `<audio>`。切换搜索模式或打开任务抽屉/弹窗时播放继续。
- **音频地址**：本地 `/api/audio?path=<相对路径>`；在线 `/api/stream?rid=<rid>&quality=<quality>`。均支持 HTTP Range（`206 Partial Content`），拖动进度条可精确 seek。

### 3. 在线试听与「下载此曲」

- **音质与队列**：默认 `mp3_128`；若结果页当前音质选择为 `mp3_320` 或 `flac` 则沿用，`auto`、`mp3_128` 及其他值按 `mp3_128`。`/api/stream` 仅允许 `mp3_128`、`mp3_320`、`flac`（其他值 400）。在线队列为当前搜索结果页 / 整张专辑 / 全部歌词结果，队列 key 形如 `online:<rid>:<quality>`，上一首/下一首在队列内循环。
- **后端代理**：`GET|HEAD /api/stream?rid=<rid>&quality=<quality>` 由后端解析直链并代理上游音频流，**不把上游直链暴露给前端**；`Content-Type` 为 `audio/mpeg` 或 `audio/flac`；无 Range → 200，单段 Range → 206 + `Content-Range`，越界/无效/多段 → 416（空 body + `Content-Range: bytes */total`）；上游忽略 Range 时后端按 `Content-Length` 自行跳过/截断；上游 416 透传 416 语义；解析失败/上游连接失败/上游非 200/206/416 → 502 JSON，缺 `rid`/非法 `quality` → 400 JSON；错误信息不包含上游直链或堆栈。
- **不落盘、不建 Job**：在线试听不写 `out_dir`、不缓存音频文件、不创建下载任务、不改变 `/api/jobs`；客户端切歌/中止时安静结束并关闭上游连接。
- **歌词**：在线试听经 `GET /api/lyric?rid=<rid>` 读取 LRC（200 `text/plain; charset=utf-8`；无歌词 200 空串；缺 `rid` 400；上游失败 502）；本地播放仍用 `GET /api/lyric?path=`。
- **手动「下载此曲」**：正在试听在线曲目时，大播放面板显示「下载此曲」（`#btnPanelDownload`；仅 `currentSource === 'online'` 时显示）；点击后调用现有单曲下载入口（与结果行下载一致，走现有 `startSongJob` 单曲下载），这是**显式用户动作**。它不会自动加入播放列表、不会自动切换播放，也不会改变试听行为；下载完成同样不会自动加入播放队列。本地曲目试听不显示该按钮。**边界**：v1.3.0 真实窗口验收仅确认该按钮显示、未实际点击（避免创建真实下载任务）；显式点击逻辑由前端 mock 验证（走 `startSongJob`、不自动入队/不切歌）。
- **错误提示**：试听/播放失败时在播放栏显示可见错误原因（`#playerAlert`/`#playerAlertText`）与「重试」（`#btnPlayerRetry`）/「关闭提示」（`#btnPlayerAlertClose`）；在线失败提示上游不可用/可能无版权或需付费，不静默失败、不自动转为下载。

### 4. 歌词同步

- 歌词由本地 vendored **`lrc-file-parser` v2.5.0（MIT）** 解析（全局 `Lyric`，`isRemoveBlankLine: true`），按 `audio.currentTime` 逐行高亮：播放时 `lyric.play(currentTime*1000)`，暂停 `lyric.pause()`，seek 后同步更新（暂停状态也更新当前行）；切歌时重建并清除旧歌词。
- 本地歌词：音频同目录、同主名 `.lrc`（如 `03 晴天 - 周杰伦.lrc` 对应 `.mp3`/`.flac`），UTF-8；无同名 `.lrc` 时 `/api/lyric?path=` 返回空串，曲目正常播放。在线歌词：`/api/lyric?rid=` 返回带时间戳的 LRC。
- 无歌词/空串时显示「暂无歌词」（`#playerLyricEmpty`）；大面板歌词容器 `#playerLyricList`（注意 `#lyricList` 是「按歌词搜歌」结果列表，不是播放器歌词容器），行 `button.lyric-line[data-time-ms][data-line-index]`，当前行 `.is-current`；**点击任意歌词行可 seek 到该行时间**（`controller.seek((timeMs - offsetMs)/1000)`，暂停时也立即高亮该行）。歌词文件不会跨目录读取。

### 5. FLAC、格式与限制

- 本地播放支持 **MP3 / FLAC** 等（接口识别 `m4a`、`ogg`、`wav`、`aac`，实际能否播放取决于当前 WebView2/Chromium 解码能力）；在线试听支持 `mp3_128`、`mp3_320`、`flac`。
- v1.3.0 不再使用 APlayer，不存在其格式白名单拦截；FLAC 由原生 `<audio>` 解码。若浏览器/WebView2 无法解码某文件或在线流播放失败，界面显示可见错误（不静默失败）；在线失败时提示上游不可用/可能无版权或需付费，不会自动转为下载。
- **已实测通过（无头 Chromium + 真实后端 8766，以及真实 WebView2 独立窗口，v1.3.0）**：无头 Chromium 自测 26/26；**真实独立窗口 `python desktop/server.py --desktop`（WebView2 159.0.4402.78，1184×781）50/50 检查通过**，0 exception / 0 console error / 0 warning / 0 unhandled rejection（仅 15 次预期 `ERR_ABORTED`）。`window.__imdPlayer.engine === 'native'`、`audioElements=1`、无 APlayer；本地 MP3《以父之名》播放/暂停/seek 55%（189.70s）/音量 0.25/119 行歌词高亮/点击第 13 行（87.14s）跳转并高亮；本地 FLAC《晴天》原生 `<audio>` 直接播放、暂停、seek 40%（107.57s）206、歌词变为「等到放晴的那天也许我会比较好一点」；下一首/上一首正常。在线试听 `228908` 3.13s 起播（`/api/stream` 200/206 `audio/mpeg`、`/api/lyric?rid=` 63 行），在线 seek 25%→65.24s 触发新 206，快速 4 次下一首无未捕获异常、上一首正常；专辑预览队列 11、歌词预览队列 10；全程 `/api/jobs` 0→0、`out_dir` 6→6 文件不变、`/api/library` 仍 3 首；在线大面板显示来源/「下载此曲」/歌词，暂停时点击歌词行 31.39s 跳转并高亮；390px 无溢出；刷新后 `audioElements=1`、paused、无 APlayer。**边界**：真实窗口未点击「下载此曲」（仅确认显示；显式点击逻辑由前端 mock 验证）；在线试听仅播约 3 秒后暂停/seek 验证；**Android 真机/模拟器与打包产物离线验证仍待后续**。完整结果见 [docs/验收记录-v1.3.0.md](../docs/验收记录-v1.3.0.md)；v1.2.0 历史实测见 [docs/验收记录-v1.2.0.md](../docs/验收记录-v1.2.0.md)。

### 6. 许可与边界

- 播放器：原生 `<audio>` + `PlayerController` + 自绘 UI；歌词：本地 vendored `lrc-file-parser` v2.5.0（MIT），位于 `web/vendor/lrc-file-parser/`（`lrc-file-parser.min.js`、`LICENSE`）；不访问运行时 CDN；来源与许可见 `web/vendor/THIRD_PARTY_NOTICES.md`（仅列当前组件）。
- **v1.2.0 历史**：v1.2.0 曾使用 APlayer v1.10.1（MIT）作为本地曲库播放内核；v1.3.0 已移除 APlayer 与 `web/vendor/aplayer/`，历史决策与实测保留在 `docs/决策记录.md` 与 `docs/验收记录-v1.2.0.md`。
- **边界**：本地播放只播放 `out_dir` 内已存在的本地音频；在线试听只播放搜索结果对应的在线流，不落盘、不建 Job、不改任务队列、不暴露上游直链；不提供「下载完成自动加入播放列表」联动；不提供在线歌词全文检索、不绕过付费墙。接口以 [docs/播放器升级接口契约-v1.3.md](../docs/播放器升级接口契约-v1.3.md) 为准（v1.2 本地端点历史契约见 [docs/播放器接口契约.md](../docs/播放器接口契约.md)）。

## 五、AI 助手对话框（v1.0.0-beta.1 起）

- **入口**：顶栏「AI 助手」（`#btnAssistant`）→ 右侧抽屉 `#assistantPanel`（桌面宽 `min(640px,100vw)`，`≤640px` 全屏；Esc 关闭；收起只隐藏、不销毁对话与看板娘状态）。左列角色槽 `[data-role="mascot-stage"]`（3:4，宽 `clamp(200px,22vw,320px)`；`<900px` 折叠为右列头部 64×64 头像槽 `#assistantStageMobile[data-collapsed="true"]`）；右列头部（标题、**模型下拉 `#assistantModelSelect`**、「新对话」「设置」「关闭」）→ 工具活动条 `#assistantToolStrip` → `<deep-chat id="assistantChat">` → 设置覆盖层 `#assistantSettings`。头部模型下拉在已配置时显示当前模型（`✓ 模型名`），选中即 `POST /api/assistant/config {model}` 保存并 toast；打开面板时自动静默拉取一次 `/api/assistant/models`（失败不影响），下拉末尾有「↻ 刷新模型列表」；对话进行中（`busy`）下拉禁用；与设置层里的模型输入框双向同步。
- **首次设置**：未配置（`configured=false`）时打开面板直接显示设置层：Base URL（以 `/v1` 结尾）、API Key（`type=password`，已有 key 时 placeholder「已保存，留空保持不变」，**永不回显**；「清除密钥」按钮发 `clear_key:true`）、模型（可点「拉取模型」从上游 `/models` 拉取放入 `<datalist>`）→「保存」→ `POST /api/assistant/config`。API Key 只存本机 `config.json` 的 `assistant.api_key`（默认全空，不预填任何厂商）；页面通过 `window.__imdAssistant` 只暴露 `configured/model/busy/lastSeq/lastEventType/messages` 等只读字段。
- **聊天 UI**：本地 vendored **deep-chat v2.5.1（MIT）**（`web/vendor/deep-chat/deepChat.bundle.js`，386,971 B，sha256 `6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84`，`LICENSE`、`README.md`、`llms.txt` 同目录）；`connect = { stream: true, handler: createAssistantHandler() }` 适配器消费后端 SSE，`requestBodyLimits.maxMessages=1`（历史由后端按会话 id 维护）；禁用 `directConnection`/`webModel`/`demo`、头像/名字/图片/GIF/音频/附件/相机/麦克风/语音输入输出/拖放；`remarkable` 关闭 HTML；深色配色写在 JS 字面量中；不访问任何 CDN。
- **后端**：`/api/assistant/config`（GET/POST，脱敏，永不返回 api_key）、`/api/assistant/chat`（POST，`text/event-stream`，事件 `delta`/`tool_call`/`tool_result`/`emotion`/`done`/`error`，1.0.0-beta.2 新增第 7 类 `confirm`，`seq` 自增，`done`/`error` 后关流；未配置 400 `NOT_CONFIGURED`，同 id 并发 409 `BUSY`，消息 ≤4000 字、请求体 ≤64KB，id `[A-Za-z0-9_-]{1,64}`）、`/api/assistant/reset`（POST）、`/api/assistant/models`（POST，可选）、`/api/assistant/confirm`（POST，1.0.0-beta.2 确认应答）。上游：OpenAI 兼容 `POST {base_url}/chat/completions`（`stream:true` + `tools`，`tool_choice:auto`）；兼容正常 SSE 与非流式整段 JSON；工具循环最多 `max_tool_rounds`（默认 6）；错码 `TIMEOUT`/`UPSTREAM`/`AUTH`/`RATE_LIMIT`/`TOO_MANY_ROUNDS`，错误文案已脱敏（去 key、URL、本机路径）。
- **14 个工具**（1.0.0-beta.2 起；v1.4.0 的 6 个 + 8 个播放列表工具）：`search_music(keyword,page?,size?)`、`search_album(keyword,page?,size?)`、`search_lyric(q,limit?)`、`download_song(rid,name?,artist?)`、`download_album(albumid,name?,artist?,rids?)`（单次最多 20 首，超限失败让用户分批）、`get_job_status(id?)`；1.0.0-beta.2 新增 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（其中 `remove_from_playlist`、`delete_playlist`、`download_playlist` 需 `confirm` 确认：SSE 发 `confirm{confirm_id,tool,action,summary,count,items?,ttl_ms:60000}`，前端确认条 → `POST /api/assistant/confirm {id, confirm_id, approve:true|false}`；拒绝/超时 `tool_result{cancelled:true}` 不发 `tool_call`）。内部直接调用 server 现有函数（不子进程、不嵌套 HTTP）；回传模型的工具结果裁剪（搜索 Top 8、总 ≤3500 字）；下载任务创建遇 BUSY 工具返回 `ok:false`。系统提示词内置中文，要求不编造、下载前需明确意图、建任务后查一次如实汇报。
- **情绪与看板娘**：后端逐字符状态机剥离正文中的 `<mood>xx</mood>`（可跨 delta chunk 拆分），合法值（9 cue 白名单）转 `emotion` 事件；看板娘只占位：`web/mascot/mascot_bus.js`（`window.IMDMascot`、纯函数 `resolveCue`、R1–R4、`window.__imdMascot`、降级回落 `placeholder`、仅 warn 一次）+ `web/mascot/renderer_placeholder.js`（`id:'placeholder'`，纯 DOM/CSS 圆点 + 中文短词：待机/在听/思考中/搜索中/处理中/完成/咦？/出错/害羞；无 canvas、无 RAF、无定时器）。现有搜索/下载/播放错误流程按契约 §8 只追加 emit。
- **离线与许可**：`web/vendor/deep-chat/`（deep-chat 2.5.1 MIT；内置依赖 remarkable、speech-to-element、@microsoft/fetch-event-source 均 MIT，见 `web/vendor/THIRD_PARTY_NOTICES.md` 与 `web/vendor/deep-chat/README.md`）；`web/vendor/deep-chat/` 必须随包（`desktop.spec` 打包 `web/vendor/` 与 `web/mascot/`，**不得打入含 key 的 config.json**）。升级 vendor：从 npm 或国内镜像下载目标版本 tarball，覆盖 `deepChat.bundle.js` 并更新 README 哈希与 notices，运行 `tests/test_mascot_contract.py`。

## 六、Agent 接入（WorkBuddy / Codex / dsh / 其他）

三种方式任选，详细说明见 [`AGENT.md`](AGENT.md)、[`agents/HTTP_API.md`](../agents/HTTP_API.md) 或界面右上角「Agent 接入」：

| 方式 | 适用 | 入口 |
|---|---|---|
| MCP | WorkBuddy 等支持 MCP 的 Agent | `mcp_server.py`（已写入 `~/.workbuddy/mcp.json`，键 `kuwo-downloader`） |
| CLI | 任何能跑 shell 的 Agent | `python kwdl.py song-search "晴天" --json`、`python kwdl.py lyric-search "从前从前有个人爱你很久" --json` |
| HTTP API | 任何能发请求的 Agent | `http://127.0.0.1:8765/api/...` |

MCP 工具（18 个）：v1.1.0 的 10 个 `search_album`、`get_album`、`download_album`、`search_song`、`download_song`、`search_lyric`、`get_job_status`、`cancel_job`、`get_config`、`set_out_dir`；1.0.0-beta.2 新增 8 个播放列表工具 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（MCP 侧不弹确认；`delete_playlist` 调用前请先向用户确认）。CLI 1.0.0-beta.2 新增 `playlists`、`playlist <id>`、`playlist-create/add/remove/rename/clear/delete/sort/reorder/download` 子命令（全部 `--json`）；播放与试听不通过 MCP/CLI 提供（HTTP 只读/流式端点可供其他客户端读取曲库、代理在线音频与歌词）。

> WorkBuddy：安装脚本已写入 `~/.workbuddy/mcp.json`，新开会话即可看到 `kuwo-downloader` 的工具；若未出现，请在连接器管理右上角「自定义连接器」点信任。dsh 使用 `infinity-music-downloader-mcp` / `serverName: infinity-music-downloader`，模板见 `agents/`。

## 七、目录说明

```
InfinityMusicDownloader/          # 默认安装目录：F:\Apps\InfinityMusicDownloader
├─ server.py         本地 HTTP 服务 + 下载任务引擎 + 本地音频/在线试听代理（127.0.0.1:8765，占用自动顺延）
├─ playlists.py      播放列表数据层（playlists.json 原子读写 / 四态 / 回写）
├─ playlists.json    播放列表运行期数据（运行后生成；不入库、不随仓库）
├─ web/index.html    网页界面（单文件深色界面 + AI 助手抽屉，引用本地 vendor 资源，不访问 CDN）
├─ web/vendor/lrc-file-parser/      lrc-file-parser v2.5.0（MIT）：lrc-file-parser.min.js / LICENSE
├─ web/vendor/deep-chat/            deep-chat v2.5.1（MIT）：deepChat.bundle.js / LICENSE / README.md / llms.txt
├─ web/mascot/       看板娘占位渲染器（mascot_bus.js / renderer_placeholder.js，零依赖）
├─ web/vendor/THIRD_PARTY_NOTICES.md  第三方开源组件来源与许可（lrc-file-parser、deep-chat）
├─ kuwo.py           上游接口封装（搜索/歌词搜索/歌词/直链/专辑）
├─ kuwo_des.py       自定义 DES 加密（换直链必需）
├─ agent_client.py   CLI 与 MCP 共用的服务客户端（自动发现/拉起服务）
├─ kwdl.py           命令行 / Agent 入口
├─ mcp_server.py     MCP 服务（stdio JSON-RPC，18 个工具）
├─ launcher.py       可选独立桌面窗口外壳（pywebview + WebView2，失败回退浏览器）
├─ install.py / uninstall.py   安装 / 卸载
├─ 启动.bat / 安装.bat / 卸载.bat
├─ config.json       （运行后生成 / 本机配置）{"out_dir": "...", "port": 8765, "assistant": {"base_url": "", "api_key": "", "model": "", ...}}（含 API Key，绝不入仓库或安装包）
├─ install_info.json （安装后生成）安装目录、版本、快捷方式、MCP 键
├─ backups/          （安装/卸载时生成）mcp.json 备份
└─ logs/             （运行后生成）server.log / mcp.log
```

仓库源码结构（开发态）：`desktop/` 为桌面端源码，`agents/` 为 Agent 配置模板与接口文档，`docs/` 为决策记录/调研/打包计划与验收记录，`core/` 为双端协议契约与向量，`android/` 为待开工的 Android 工程（播放/试听复用方案见 [android/README.md](../android/README.md)），`_private/` 为本地私有资料（已 gitignore，不入库）。

> 安装与打包（含 PyInstaller 单文件 exe）必须把 `web/vendor/`（`lrc-file-parser`、`deep-chat` 的 js/LICENSE/README 与 `THIRD_PARTY_NOTICES.md`，不含 APlayer）与 `web/mascot/` 一并带上，否则播放器歌词引擎与 AI 助手聊天界面无法离线加载；`desktop/install.py` 的 `APP_FILES` 已含 `playlists.py`（1.0.0-beta.2 播放列表数据层，需随包）；**不得打入含 API Key 的 `config.json`**；`desktop/playlists.json` 是运行期数据，**不进安装包**；打包要点见 [docs/最终打包计划.md](../docs/最终打包计划.md)。

## 八、常见问题

- **端口被占用**：服务会自动尝试 8766、8767… 并把实际端口写回 `config.json`；自动打开界面时不用手动记端口。实际地址以 `python imd.py ping --json` 为准。
- **已有实例在运行**：再次双击快捷方式只会打开界面并指向已运行的服务，不会重复启动。若检测到旧版实例：空闲时自动令其退出后迁移；旧版仍在下载时新版拒绝启动（不会双后端并存），请等旧任务完成或取消后重试。
- **关闭服务**：界面右上角「退出」按钮，或调用 `POST /api/shutdown`；下载进行中请勿关闭。常驻后台占用极小。
- **某首歌失败**：多为版权/付费曲目或该曲暂无可用资源；可换音质（如 MP3 128K）重试该曲。
- **按歌词搜不到**：换更完整的一行歌词，或加上歌名/歌手提示；匹配基于歌词文本，请尽量使用记得准确的片段。
- **下载目录**：默认 `E:\Music\InfinityMusicDownloader`，建议放空间充足的盘；一张 10 首的无损专辑约 250–400 MB。
- **能在线试听吗**：可以。单曲 / 专辑详情 / 歌词搜索结果行内点「试听」即在线流式播放；默认 `mp3_128`，结果页音质选 `mp3_320`/`flac` 时沿用（`auto` → `mp3_128`）。在线试听经后端 `/api/stream` 代理，不落盘、不创建下载任务、不暴露上游直链；需要保存请点播放面板「下载此曲」或结果行下载按钮。也支持播放本地已下载音乐（「本地曲库」）。没有「下载完成自动加入播放列表」的联动。
- **在线试听没声音 / 失败**：确认服务已重启到 v1.3.0；`/api/stream` 返回 502 多为上游无法解析（可能无版权或需付费）或上游连接失败，400 多为缺 `rid` 或 `quality` 不在 `mp3_128`/`mp3_320`/`flac` 中；界面会显示可见错误，可换音质或换曲目重试。试听失败不会自动下载。
- **试听后为什么没有文件 / 没有任务**：这是设计行为——试听只流式播放，不落盘、不建 Job、不改任务队列。需要保存请显式点「下载此曲」或结果行下载按钮（创建单曲下载任务）。
- **本地曲库为空 / 找不到刚下载的歌**：确认音频已下载到当前下载目录（默认 `E:\Music\InfinityMusicDownloader`，可在界面顶部查看/修改），扩展名为 `mp3/flac/m4a/ogg/wav/aac` 且文件非空；点曲库「刷新」；改过下载目录后重新打开曲库。
- **FLAC 能播放吗**：v1.3.0 用原生 `<audio>` 解码本地与在线 FLAC（不再有 APlayer 格式白名单）；依赖较新的 WebView2/Chromium。**无头 Chromium 与真实 WebView2 独立窗口（159.0.4402.78）均已实测本地 FLAC《晴天》直接原生播放、暂停、206 seek（40%→107.57s）与歌词同步**；详见 [docs/验收记录-v1.3.0.md](../docs/验收记录-v1.3.0.md)（v1.2.0 历史见 [docs/验收记录-v1.2.0.md](../docs/验收记录-v1.2.0.md)）。若某个 FLAC 在当前环境无法解码，请更新 WebView2 Runtime、改用 MP3 或在线试听改用 `mp3_128`/`mp3_320`，界面会显示可见错误。
- **拖动进度条没反应 / 无法 seek**：本地 `/api/audio` 与在线 `/api/stream` 都需返回 `206` 与 `Content-Range`；若服务仍是旧版本实例（v1.2.0 没有 `/api/stream`），请重启到 v1.3.0 后再试。不要用 `file://` 或直接双击音频文件替代界面播放。
- **歌词不显示或不同步**：本地歌词需与音频同文件夹、主名一致（如 `03 晴天 - 周杰伦.flac` ↔ `03 晴天 - 周杰伦.lrc`），UTF-8；在线歌词由 `/api/lyric?rid=` 提供。无歌词/空串时显示「暂无歌词」。歌词由 `lrc-file-parser` 随进度高亮，点击歌词行可跳转；若页面仍加载旧 APlayer 资源，重启到 v1.3.0 并强制刷新。
- **播放报 400 / 404 / 502**：本地播放 `400` 多为路径不合法（只接受下载目录内相对路径，不要传 `E:\...` 或 `..`），`404` 为文件不存在/空文件；在线试听 `400` 为缺 `rid`/非法 `quality`，`502` 为上游解析/连接/状态失败。重新打开曲库或重试试听。
- **播放列表数据在哪 / 删列表会删文件吗**：数据在 `desktop/playlists.json`（运行期数据，不入库、不进安装包）。删列表 / 清空 / 移除条目**只改列表数据，不会删除任何本地音频文件**；条目显示「文件已移除」表示 `path` 已不在当前曲库（文件被移走/删了），有 rid 可「重下」。
- **AI 助手删列表 / 批量下载没反应**：这是 `confirm` 确认：先弹确认条，点「确认」后才执行（60 秒未点是取消）；`tool_result{cancelled:true}` 是用户取消，不算错误。
- **启动失败/无响应**：查看 `<安装目录>\logs\server.log`、`logs\mcp.log`；也可双击桌面「Infinity Music Downloader」或 `<安装目录>\启动.bat`。

## 九、声明

本工具仅供学习、研究和备份个人合法拥有的音乐使用。所有音乐内容的版权归原权利人所有，请勿用于商业传播或侵权用途。本项目不含、不分发、不引用任何第三方应用的 APK、反编译代码或资源文件；前端歌词解析使用开源 `lrc-file-parser` v2.5.0（MIT），AI 助手聊天界面使用开源 `deep-chat` v2.5.1（MIT），来源与许可见 `web/vendor/THIRD_PARTY_NOTICES.md`（v1.2.0 曾用的 APlayer 已在 v1.3.0 移除，不再随仓库/安装包分发）。完整声明见 [DISCLAIMER.md](../DISCLAIMER.md)。
