# Infinity Music Downloader（无限音乐下载器）

通用本地音乐下载、播放与试听工具：搜索并下载单曲、搜索并下载专辑、**按歌词搜歌名**、统一管理下载任务与配置、**播放列表（1.0.0）**，并可在界面里**播放已下载到本地的音乐**与**在线试听搜索/专辑/歌词结果**。目标同时支持 **Windows 桌面** 与 **Android**，让多个 AI Agent（WorkBuddy、Codex、dsh 等）通过同一套接口共享同一个服务、配置与任务队列。

前四类能力同等重要，在网页界面、CLI、MCP、HTTP API 中均可见；**播放列表（1.0.0 新增）**是全入口能力（界面 / HTTP / MCP / CLI / AI 助手）；「播放与试听」是 v1.2.0 引入、v1.3.0 升级的**界面能力**，不新增 MCP 工具或 CLI 命令：

| 能力 | 说明 |
|---|---|
| **音乐搜索与下载** | 按歌名/歌手搜索单曲，查看时长、封面与可用音质；支持单曲一键下载，也支持结果多选批量下载（`kind: "song"` / `"songs"`）。结果行内可「试听」（在线流式，不下载）。 |
| **专辑搜索与下载** | 按专辑名/歌手/专辑 ID/链接搜索专辑，查看详情与曲目，整张或勾选曲目下载（`kind: "album"`）。专辑详情每首曲目可「试听」。 |
| **按歌词搜歌名** | 输入一段歌词（纯歌词片段、歌词 + 歌名/歌手提示、带引号的句子），返回匹配的歌曲、命中歌词行、片段与匹配度，可直接试听或下载对应单曲。 |
| **下载管理与配置** | 统一任务队列与进度、取消任务、跳过已存在文件、音质逐级降级、同名 `.lrc` 歌词、下载目录设置（系统原生文件夹选择框）、多 Agent 共享状态。 |
| **播放与试听** | **本地曲库**：播放 `out_dir` 中已存在的 MP3 / FLAC 等本地音频；**在线试听**：单曲/专辑/歌词结果行内「试听」，经后端 `/api/stream` 代理流式播放（默认 `mp3_128`，可选 `mp3_320`/`flac`；不落盘、不建 Job、不暴露上游直链）。支持播放/暂停、进度 seek、上一首/下一首、音量、播放列表、逐行歌词同步；试听面板可手动「下载此曲」，与下载队列解耦（不自动入列、不自动下载）。 |
| **AI 助手对话框（v1.4.0）** | 顶栏「AI 助手」打开右侧对话抽屉（左看板娘定稿立绘 + 右聊天区）。自备 OpenAI 兼容 API（Base URL / API Key / 模型，在设置面板填写），模型通过 function calling 调用软件自身能力（搜歌、搜专辑、搜歌词、下单曲/专辑下载、查任务），流式回显到界面。聊天 UI 基于本地 vendored **deep-chat v2.5.1（MIT）**，离线加载；API Key 只存本机 `config.json`、永不下发前端；不新增 MCP 工具或 CLI 命令。 |
| **播放列表（1.0.0）** | 服务端持久化的命名歌单（`desktop/playlists.json`），**混合型**：已下载的本地曲目与还没下载的在线曲目可共用一个列表；条目四态（已下载 / 下载中 / 待下载 / 文件已移除）；支持新建/改名/删除、加歌/移除/清空、按添加时间/歌名/歌手/手动排序（上移下移）；「下载全部」把整列表待下载曲目建成 **1 个 `kind:"songs"` 任务**（文件夹=列表名，完成后回写路径），点待下载行也可单曲下单；界面从简（复用现有样式）。AI 助手新增 8 个播放列表工具（删列表 / 清空或移除 / 批量下载前先 `confirm` 等用户确认）；MCP 工具 10 → 18、CLI 新增 `playlist-*` 子命令。**永不删除任何本地音频文件。** |

> **开源许可**：本项目代码以 [MIT License](LICENSE) 发布（第三方前端组件保留各自许可，见 [desktop/web/vendor/THIRD_PARTY_NOTICES.md](desktop/web/vendor/THIRD_PARTY_NOTICES.md)）。参与贡献见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题见 [SECURITY.md](SECURITY.md)。Windows 成品（主程序 / 便携 zip / 一键安装器）作为 GitHub Release 附件分发，仓库不提交 dist/。
>
> 仅供个人学习与技术研究使用。本项目不含、也不分发任何第三方应用的代码、资源或重打包文件，音频版权归原权利人所有。详见 [DISCLAIMER.md](DISCLAIMER.md)。
>
> **版本命名（2026-12-25 起）**：对外版本从 **v1.0.0** 起。此前为公开发布前的前史阶段，正文里标注的 `v1.0`–`v1.4.0` 均为**内部迭代号**（仅存于 `docs/` 历史档案，不对应任何对外发布）。当前正式版 **v1.0.0**（2026-12-27 由 beta.2 升级，含上轮全部功能）；之后依次为 `v1.0.0-rc.N` → `v1.0.0` 正式版 → `v1.1.0`…。规则见 `docs/决策记录.md` 第 16 条。
>
> **界面 v2（2026-12-27）**：设计 ⑥ v2（`design/mascot/06_ui/` 已验收）已落地到软件端 `desktop/web/` —— 玻璃外壳 / 悬浮侧栏 / 双壁纸与流体背景 / 壁纸抽屉 / 设置面板 / 定稿看板娘 `art` 渲染器。新资产在 `desktop/web/ui-v2/`，映射与偏差见 [docs/设计落地对照表.md](docs/设计落地对照表.md)，验收见 [docs/验收记录-UI-v2与看板娘落地.md](docs/验收记录-UI-v2与看板娘落地.md)。Windows 冻结主程序、便携 zip 与一键安装器见 dist/（1.0.0 正式版；SHA-256 见 dist/SHA256SUMS.txt 与 [docs/发布说明-1.0.0.md](docs/发布说明-1.0.0.md)）。

## 当前状态

| 模块 | 状态 | 说明 |
|---|---|---|
| `desktop/` | 可用（v1.0.0 正式版） | 本地 HTTP 服务 + 深色网页界面 + 单曲/专辑/歌词搜歌 + 下载管理 + **本地曲库、在线试听与自绘播放器** + **AI 助手对话框（v2 玻璃界面；deep-chat，看板娘定稿立绘）** + **播放列表** + Agent 接口 + 独立窗口外壳（pywebview/WebView2） |
| `_private/` | 仅本地 | 本地私有资料（已 gitignore，不入库、不对外分发） |
| `core/` | 已建 | 双端共享的协议契约与 DES 测试向量；含 `/api/audio`、`/api/stream` 的 Range/路径安全/不落盘约定 |
| `android/` | 待开工 | Kotlin + Compose 工程将落在此目录；播放/试听拟以 WebView + 本机 HTTP + 同一套前端/`lrc-file-parser` 复用，Kotlin 实现 `/api/stream` 代理，详见 [android/README.md](android/README.md) |
| `agents/` | 已建 | WorkBuddy / Codex / dsh 接入配置与说明 |

当前版本 **v1.0.0**（正式版，2026-12-27 发布；`APP_ID` 仍为 `infinity-music-downloader`；MCP 18 个工具；CLI `playlist-*`；A2 应用图标 `icon_app_A`、A3 默认下载质量持久化、A4「下载与保存设置」弹窗、C 退出健壮性修复）。本地服务地址：`http://127.0.0.1:8766/`（默认 8765，被占用自动顺延；实际端口以 `python imd.py ping --json` 为准），默认下载目录 `E:/Music/InfinityMusicDownloader`。

> **1.0.0 正式版（2026-12-27）**：/api/ping 应返回 1.0.0。Windows 产物（GitHub Release 附件；仓库 dist/ 已被 .gitignore 排除）：InfinityMusicDownloader-Setup-1.0.0.exe（**一键安装/升级**，双击按提示安装到 F:/Apps/InfinityMusicDownloader 并自动建快捷方式、迁移配置、启动）、InfinityMusicDownloader.exe（冻结主程序）、InfinityMusicDownloader-portable.zip（便携版）；校验值见 SHA256SUMS.txt 与 [docs/发布说明-1.0.0.md](docs/发布说明-1.0.0.md)。冻结 exe 运行期数据在 %APPDATA%/InfinityMusicDownloader；安装器会把源码安装版的 config.json/playlists.json 迁移过去（目标已有则不覆盖）。
>
> 从 1.0.0-beta.1 升级到 1.0.0-beta.2：`/api/ping` 应返回 `1.0.0-beta.2`。本版新增「播放列表」（`/api/playlist*`、AI 助手 8 个新工具 + SSE `confirm` 事件、MCP 8 个新工具、CLI `playlist-*`）；数据存 `desktop/playlists.json`（运行期数据，不入库、不随仓库），不修改 `config.json`/`out_dir`，既有下载与播放行为不变。
>
> 从内部迭代 v1.3.0 升级：请先关闭旧的独立窗口/服务进程，再用当前版本启动；`/api/ping` 应返回 `1.0.0-beta.1`。本版新增 AI 助手对话框（`/api/assistant/*`，vendored `deep-chat` v2.5.1（MIT））与看板娘占位渲染器；已下载的音乐与 `config.json` 无需迁移（`config.json` 缺 `assistant` 时自动补空默认值）。
>
> 从 v1.2.0 升级到 v1.3.0：`/api/ping` 应返回 `1.3.0`；v1.3.0 移除了 APlayer 内核与 `desktop/web/vendor/aplayer/`，改为原生 `<audio>` + `PlayerController` + 自绘 UI + `lrc-file-parser`，并新增在线试听。

## 快速开始（Windows）

```bash
# 方式一：双击桌面快捷方式（安装版）
#   Infinity Music Downloader.lnk
# 安装目录：F:\Apps\InfinityMusicDownloader（默认优先 F 盘，不可用时依次回退 E / D / 用户目录）
# 默认下载目录：E:\Music\InfinityMusicDownloader

# 方式二：从本仓库启动（默认独立桌面窗口，无地址栏；缺 WebView2 自动回退浏览器）
python desktop/server.py --desktop

# 仅起服务，用浏览器打开
python desktop/server.py --open

# 方式三：命令行（任何 Agent 都能调；支持 --json）
python imd.py ping --json
python imd.py song-search "晴天" --json
python imd.py lyric-search "从前从前有个人爱你很久" --json
python imd.py song-download 228908 --quality auto --wait --json
python imd.py album-search "叶惠美" --json
python imd.py album 1293 --json
python imd.py album-download 1293 --quality auto --wait --json
python imd.py jobs --json
python imd.py guide --json
python imd.py playlists --json                        # 播放列表摘要（1.0.0-beta.2）
python imd.py playlist <playlist_id> --json           # 播放列表详情
```

界面里可先下载音乐，再点顶部「本地曲库」播放；也可在单曲 / 专辑 / 歌词搜索结果行内点「试听」在线试听（不落盘、不建下载任务）；详见下文「播放与试听」。

更改下载目录时，界面提供「浏览文件夹…」按钮，直接弹出 Windows 原生目录选择框；也可通过 API `/api/browse-folder` 或 `imd.py set-dir` 调用。无人值守的 Agent 请直接用 `set-dir` 指定绝对路径。

安装 / 更新：在 `desktop/` 双击 `安装.bat`，或执行 `python desktop/install.py`（可选 `--target`、`--no-shortcut`、`--no-mcp`、`--no-launch`）。卸载：运行安装目录下的 `卸载.bat`，已下载的音乐保留。

## 播放与试听（v1.3.0）

### 本地曲库

- **入口与使用**：先通过单曲/专辑/多曲任务把音频下载到当前下载目录（`out_dir`）→ 在界面顶栏点「本地曲库」（带曲目数徽标；首屏也有曲库入口）→ 点某首曲目的「播放」（弹窗内也可「播放全部」）。播放器以整个本地曲库为播放列表，支持播放/暂停、拖动进度条 seek、上一首/下一首、音量、播放列表与歌词同步。
- **曲目来源**：递归列出 `out_dir` 下（含子文件夹）已存在且非空的本地音频（`mp3`、`flac`、`m4a`、`ogg`、`wav`、`aac`），自动识别同名 `.lrc`；不列出非音频文件，不读取 `out_dir` 以外的路径。曲库为空时按界面提示先下载音乐或检查下载目录。
- 音频经本地只读端点 `GET /api/audio?path=<相对路径>` 流式提供，支持 HTTP Range（`206 Partial Content`），因此拖动进度条可精确 seek；`path` 一律使用接口返回的相对路径（`/` 分隔），不出现 `E:\` 等 Windows 绝对路径。

### 在线试听

- **入口**：单曲搜索结果每行「试听」、专辑详情每首曲目「试听」、歌词搜索结果每张结果卡「试听」。点击后以当前结果集合构建**在线播放队列**（至少包含被点曲目），从被点曲目开始播放；不创建下载任务、不写文件、不改任务队列。
- **音质**：默认 `mp3_128`；若结果页当前音质选择为 `mp3_320` 或 `flac` 则沿用，`auto` 及其他值按 `mp3_128`。仅允许 `mp3_128`、`mp3_320`、`flac`。
- **后端代理**：音频经 `GET /api/stream?rid=<rid>&quality=<quality>` 由后端解析并代理上游字节流，**不把上游直链暴露给前端**；支持 Range 200/206/416/HEAD，可拖动进度条 seek；不落盘、不缓存音频文件、不创建 Job、不改变 `/api/jobs`；上游失败返回明确 JSON 错误（400/502），不包含上游直链或堆栈。
- **歌词**：在线试听通过 `GET /api/lyric?rid=<rid>` 读取带时间戳的 LRC（200 `text/plain; charset=utf-8`，无歌词 200 空串；缺 rid 400，上游失败 502）。
- **互斥与队列**：同一时刻只播放一个音源；点击本地曲目切到本地队列，点击「试听」切到在线队列；本地/在线队列各自支持上一首/下一首与播放列表；快速切歌/seek 产生的 `audio.play()` Promise rejection 会被安全处理，不留未捕获异常。

### 播放器与歌词

- 播放内核唯一为浏览器原生 `<audio>`（全页仅一个播放实例），由 `PlayerController` 统一封装 `load / play / pause / next / prev / seek / setVolume / getState / onEvent`，UI 只调用该层。
- 自绘界面：**底部迷你栏**（封面、歌名/歌手、来源标识「本地」/「在线试听」、播放/暂停、上一首/下一首、进度条、音量、展开、播放列表、停止）+ **可展开大播放面板**（大封面/黑胶视觉、歌名/歌手/专辑、来源、进度与时间、播放/暂停/上下曲、音量、逐行滚动歌词、播放列表）。
- **专辑封面**：迷你栏与大播放面板显示当前曲目封面——在线搜索结果用结果自带 `cover`；本地曲库 / 播放列表曲目经 `GET /api/cover` 解析（同目录封面图 → 音频内嵌封面 ID3 APIC / FLAC PICTURE / MP4 covr → kuwo 搜索封面并缓存到 `desktop/cover_cache/`）；播放列表行、本地曲库行也显示小封面缩略图（失败回退 ♪）。
- 歌词由本地 vendored **`lrc-file-parser` v2.5.0（MIT）** 解析并与 `audio.currentTime` 同步逐行高亮；支持点击任意歌词行跳转到该行时间（暂停时也更新高亮）；无歌词/空串时显示「暂无歌词」。
- 切换搜索模式、打开任务抽屉/弹窗时播放继续；刷新/点击停止/销毁时停止播放并清理 `src`，不留孤儿 `<audio>`；390px 窄屏可用、无横向溢出；页面不出现 `E:\` 等 Windows 绝对路径或 Windows 专属 API。

### 手动「下载此曲」与下载队列

- 正在试听在线曲目时，播放面板提供「下载此曲」按钮（仅当前音源为在线试听时显示）；点击后调用现有单曲下载入口（与结果行下载一致），**这是显式用户动作**。
- **试听与下载队列解耦**：试听不落盘、不创建 Job、不改任务队列；「下载此曲」不会自动把歌曲加入播放列表，也不会自动切换播放；下载完成不会自动加入播放队列（留待后续版本）。本地播放同样不创建下载任务、不触发新下载。
- 说明：v1.3.0 真实窗口验收仅确认「下载此曲」按钮显示，**未实际点击**（避免验收中创建真实下载任务）；其显式点击逻辑由前端 mock 验证（走现有 `startSongJob`，不自动入队/不切歌）。

### 格式、FLAC 与限制

- 本地曲库支持 **MP3 / FLAC** 等本地音频（接口同时识别 `m4a`、`ogg`、`wav`、`aac`，实际能否播放取决于当前 WebView2/Chromium 的解码能力）；在线试听支持 `mp3_128`、`mp3_320`、`flac`。
- v1.3.0 不再使用 APlayer，不存在其格式白名单拦截；FLAC 由原生 `<audio>` 解码。若浏览器/WebView2 无法解码某个文件或在线流播放失败，界面会显示可见错误（不静默失败）；在线试听失败时提示上游不可用/可能无版权或需付费，不会退化为下载。
- **已实测通过（无头 Chromium + 真实后端 8766，以及真实 WebView2 独立窗口，v1.3.0）**：无头 Chromium 自测 26/26；**真实独立窗口 `python desktop/server.py --desktop`（WebView2 159.0.4402.78，1184×781）50/50 检查通过**，0 exception / 0 console error / 0 warning / 0 unhandled rejection（仅 15 次预期 `ERR_ABORTED`）。`window.__imdPlayer.engine === 'native'`、`audioElements=1`、无 APlayer；本地 MP3《以父之名》播放/暂停/seek 55%（189.70s）/音量 0.25/119 行歌词高亮/点击第 13 行（87.14s）跳转并高亮；本地 FLAC《晴天》原生 `<audio>` 直接播放、暂停、seek 40%（107.57s）206、歌词变为「等到放晴的那天也许我会比较好一点」；下一首/上一首正常。在线试听 `228908` 3.13s 起播（`/api/stream` 200/206 `audio/mpeg`、`/api/lyric?rid=` 63 行），在线 seek 25%→65.24s 触发新 206，快速 4 次下一首无未捕获异常、上一首正常；专辑预览队列 11、歌词预览队列 10；全程 `/api/jobs` 0→0、`out_dir` 6→6 文件不变、`/api/library` 仍 3 首；在线大面板显示来源/「下载此曲」/歌词，暂停时点击歌词行 31.39s 跳转并高亮；390px 无溢出；刷新后 `audioElements=1`、paused、无 APlayer。**边界**：真实窗口仅确认「下载此曲」显示、未实际点击（显式点击逻辑由前端 mock 验证：走现有 `startSongJob`，不自动入队/不切歌）；在线试听仅播约 3 秒后暂停/seek 验证；**Android 真机/模拟器与 PyInstaller 打包产物离线验证仍待后续**。完整结果见 [docs/验收记录-v1.3.0.md](docs/验收记录-v1.3.0.md)；v1.2.0 历史实测见 [docs/验收记录-v1.2.0.md](docs/验收记录-v1.2.0.md)。

### 实现与许可

- 播放器：原生 `<audio>` + `PlayerController` + 自绘迷你栏/大播放面板；歌词：本地 vendored **`lrc-file-parser` v2.5.0（MIT）**，位于 `desktop/web/vendor/lrc-file-parser/`（`lrc-file-parser.min.js`、`LICENSE`），不访问运行时 CDN；第三方组件来源与许可见 [desktop/web/vendor/THIRD_PARTY_NOTICES.md](desktop/web/vendor/THIRD_PARTY_NOTICES.md)。
- **v1.2.0 历史**：v1.2.0 曾使用 APlayer v1.10.1（MIT）驱动本地曲库播放；v1.3.0 因在线试听与深度 UI 定制需要已移除 APlayer，`desktop/web/vendor/aplayer/` 不再存在，历史决策与实测记录保留在 [docs/决策记录.md](docs/决策记录.md) 与 [docs/验收记录-v1.2.0.md](docs/验收记录-v1.2.0.md)。
- 后端端点：本地只读 `GET /api/library`、`GET /api/audio?path=`、`GET /api/lyric?path=`；在线只读 `GET /api/stream?rid=&quality=`、`GET /api/lyric?rid=`。详见 [agents/HTTP_API.md](agents/HTTP_API.md)、[docs/播放器升级接口契约-v1.3.md](docs/播放器升级接口契约-v1.3.md)（v1.2 本地契约历史见 [docs/播放器接口契约.md](docs/播放器接口契约.md)）。
- **Android 复用**：Android 端计划以 WebView + 本机 `127.0.0.1` HTTP 服务承载同一套前端与 `lrc-file-parser`，Kotlin 实现等价的 `/api/audio`、`/api/stream`（移植直链解析 + Range 代理，不落盘）、`/api/lyric`；本次仅 PC 落地，**Android 真机/模拟器仍需后续验证**，方案与限制见 [android/README.md](android/README.md)。

## AI 助手对话框（v1.4.0）

- **入口与使用**：顶栏点「AI 助手」→ 右侧抽屉（左看板娘定稿立绘 + 右聊天区）。首次使用会直接显示设置层：填写**你自己的 OpenAI 兼容 API** 的 Base URL（以 `/v1` 结尾，例如本机网关地址）、API Key 与模型名 → 保存 → 即可对话。API Key 只保存在本机 `desktop/config.json` 的 `assistant.api_key`，**永不回显到页面、日志或工具参数**（接口只返回 `has_key`）；页面不直连模型，不启用 deep-chat 的直连/Web Model 能力。
- **能做什么**：模型通过 14 个工具调用软件自身能力（原有 6 个 `search_music`（搜歌）、`search_album`（搜专辑）、`search_lyric`（按歌词搜歌名）、`download_song`（创建单曲下载任务）、`download_album`（创建专辑下载任务，单次最多 20 首）、`get_job_status`（查任务）不变；1.0.0-beta.2 新增 8 个播放列表工具 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`，其中 `remove_from_playlist` / `delete_playlist` / `download_playlist` 需 `confirm` 确认）；回复流式显示，工具过程显示在聊天区上方的活动条（不插入假消息），看板娘占位槽随状态切换（待机/在听/思考中/搜索中/处理中/完成/咦？/出错/害羞）。
- **聊天 UI**：基于本地 vendored **deep-chat v2.5.1（MIT）**（`desktop/web/vendor/deep-chat/deepChat.bundle.js`，386,971 B，sha256 `6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84`），离线加载、不访问 CDN；禁用附件/图片/相机/麦克风/语音输入输出；正文按纯文本渲染（关闭 HTML）。
- **后端**：`/api/assistant/config`（GET/POST，脱敏）、`/api/assistant/chat`（POST，SSE：`delta`/`tool_call`/`tool_result`/`emotion`/`done`/`error`，1.0.0-beta.2 新增第 7 类 `confirm`，`seq` 自增）、`/api/assistant/reset`（POST）、`/api/assistant/models`（POST，可选拉取模型列表）、`/api/assistant/confirm`（POST，1.0.0-beta.2 确认应答）；纯 Python 标准库，不新增依赖。1.0.0-beta.2 起 MCP 新增 8 个播放列表工具（10 → 18）、CLI 新增 `playlist-*` 子命令。
- **看板娘**：定稿美术渲染器 `desktop/web/mascot/renderer_art.js`（`id:'art'`，2026-12-27 UI v2 落地；`ui-v2/assets/mascot_stage.png` + 4 态徽章，纯 DOM/CSS，无 canvas/第三方库）经 `mascot_bus.js` 的渲染器注册接入；画面加载失败时回落 `renderer_placeholder.js`。事件总线与 `window.IMDMascot` 接口按 [docs/对话框与看板娘预留契约.md](docs/对话框与看板娘预留契约.md)（v1.3：背景流体 canvas 例外、看板娘 stage 子树仍无 canvas）落地。
- 详见 [agents/HTTP_API.md](agents/HTTP_API.md) 第 5 节与 [docs/验收记录-v1.4.0.md](docs/验收记录-v1.4.0.md)。

## 播放列表（1.0.0-beta.2）

- **入口与形态**：顶栏「播放列表」→ 独立面板（`#playlistsPanel`，左列列表 / 右列条目 + 排序抽屉 `#plSortDrawer`）。列表为**混合型**：已下载的本地曲目与还没下载的在线曲目共用一个列表；条目四态 `downloaded` 已下载 / `downloading` 下载中 / `pending` 待下载 / `missing` 文件已移除（读详情实时计算，不落盘，判定顺序：downloading → downloaded → missing → pending）。**界面从简**：复用现有 class / 弹窗 / toast，不做新设计体系。
- **数据与存储**：`desktop/playlists.json`（`APP_DIR`，与 `config.json` 同目录；**运行期数据，不入库、不随仓库**）；`{"version":1,"playlists":[...]}`，列表含 `id`（`pl_`+8 位小写十六进制）、`name`、`created_at`、`updated_at`、`sort{mode,dir}`、`items[]`；条目含 `key`（有 `rid` 用 `rid`，无 `rid` 用 `local:<path>`）、`rid?`、`path?`（相对 `out_dir`、`/` 分隔）、`name`、`artist`、`album`、`duration`、`has_lossless`、`added_at`、`source`。上限：≤50 个列表、≤500 首/列表、名称 1–40 字（可重名、可空列表）。`PLAYLISTS_LOCK` 内读改写 + 临时文件 `os.replace` 原子写；JSON 损坏改名 `playlists.json.bad-<ts>` 后按空数据继续（不 500）。**不写 `config.json`/`out_dir`，不以 `localStorage` 为主存储。**
- **排序**：`POST /api/playlist/sort` 支持 `added`（按 `added_at,key`）/ `title`（`name.casefold()`）/ `artist`（`artist.casefold()`，空 artist 排最前）/ `manual`（保持当前数组顺序只记 sort），`dir=asc|desc`；排序立即落到 `items` 数组并落盘。选「手动」后每行出现 `↑` `↓`（`POST /api/playlist/reorder`，`keys` 必须为全部 key 的一个排列）；服务端字典序（casefold 码点），不做拼音。
- **批量下载与回写**：`POST /api/playlist/download` 取 `state==pending` 且 `rid` 非空的条目（按数组顺序）→ **恰好 1 个 `kind:"songs"` Job**（`collection.name`=列表名 → 落盘 `out_dir/<列表名>/01 歌名 - 歌手.<ext>`；`quality:"auto"`、`lyric:true`、`overwrite:false`；**不设 20 首上限**）；`downloaded`/`downloading`/`missing` 与纯本地条目自动跳过并回报 `skipped`；无待下载 400「没有待下载的曲目」，已有任务 409 `BUSY`。完成后 `_reconcile_playlist_items()` 把 `done`/`skipped` 条目相对 `path` 回写；每次播放列表读写接口进入时、`_prune_jobs()` 之前调用（幂等）。点 `pending` 行 → 现有 `POST /api/job`（`kind:"song"`）。`download_song`/`download_album` 的 20 首上限不变。
- **加歌入口**：搜索结果、歌词结果、专辑详情、本地曲库、播放器大面板的 `＋` / 「加到列表」→ 统一 `openAddToPlaylist(item)` 弹层（已有列表逐行或「新建列表并加入」）；单条添加。
- **预览试听（列表内）**：`pending` / `downloading` / `missing` 且带 `rid` 的行提供「试听」按钮（`data-pl-act="preview"`）→ 以列表内全部「未下载且有 rid」条目按列表顺序构建在线试听队列并从该行起播（`/api/stream`，默认 `mp3_128`）；工具栏「▶ 试听全部 (N)」（`#plPreviewAll`）按列表顺序构建**混合试听队列**（已下载→本地 `/api/audio`，未下载且有 rid→在线 `/api/stream`）。试听不落盘、不建 Job、不改任务队列；点 `pending` 行仍为下载（行为不变）。
- **播放界面查看 / 调整播放列表**：大播放面板头部「播放列表」（`#btnPanelPlaylists`）与迷你栏「播放列表」（`#btnPlayerPlaylists`）打开播放界面浮层 `#playerPlaylistPanel`（`#pplSelect` 选列表、行 `.ppl-row`）：可看状态徽标、点行播放/试听、`↑` `↓` 调序（`POST /api/playlist/reorder`，置 manual）并同步当前播放队列顺序（不打断正在播放的曲目）、「移出」（`POST /api/playlist/remove`，不删本地文件）、「完整面板」（`#pplOpenFull`）跳完整播放列表面板；播放来自播放列表时大面板显示 `#panelPlaylistChip`「播放列表：《…》」，队列浮层来源显示「播放列表《…》」。
- **封面**：播放列表行（含播放界面浮层）显示小封面缩略图；播放器封面对已下载本地曲目走 `/api/cover?path=…`（sidecar / 内嵌 / 远程缓存），未下载在线曲目走 `/api/cover?rid=…&name=…&artist=…`（kuwo 搜索匹配后缓存）；`/api/library` 的 track 也带 `cover` URL。
- **AI 助手**：新增 8 个工具（6 → 14）`list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`。其中 `remove_from_playlist`（`all:true` 清空）、`delete_playlist`、`download_playlist` 执行前先发 SSE 第 7 类事件 `confirm` 挂起等用户点确认（`POST /api/assistant/confirm {id, confirm_id, approve}`，60 秒超时按取消）；拒绝/超时 `tool_result{cancelled:true}`，不发 `tool_call`。
- **对外入口**：HTTP `/api/playlists`、`/api/playlist`、`/api/playlist/{rename,delete,add,remove,clear,sort,reorder,download}`（详见 [agents/HTTP_API.md](agents/HTTP_API.md) 第 6–7 节）；MCP 8 个同名新工具（10 → 18）；CLI `playlists`、`playlist <id>`、`playlist-create/add/remove/rename/clear/delete/sort/reorder/download`；`/api/agent/guide` 新增 `playlists` 对象与 `assistant.sse_events` 的 `confirm`。
- **边界**：**永不删除任何本地音频文件**（删列表/清空/移除只改 `playlists.json`）；不做 m3u 导出、封面、合并/复制、云同步；不改现有 6 个 AI 工具语义、9 个 cue 与既有 SSE 6 类事件字段。

## 按歌词搜歌名

- 入口：网页首屏「按歌词搜」模式、CLI `python imd.py lyric-search "<歌词>" --json`、MCP `search_lyric`、HTTP `GET /api/search/lyric?q=&limit=`。
- 输入容错：纯歌词片段、歌词 + 歌名/歌手提示、带引号的句子均可；空输入返回明确提示（HTTP 400）。
- 返回字段：`rid`、`name`（`title` 为兼容别名）、`artist`、`album`、`duration`、`cover`、`has_lossless`、`lyric_snippet`、`matched_line`、`score`（0–100，降序）、`qualities`。
- 命中结果可直接点结果卡「试听」在线试听（不落盘、不建 Job），也可用 `rid` 创建 `kind: "song"` 下载任务（显式下载）。
- 实现要点：上游没有独立的歌词全文检索接口；普通歌曲搜索会隐式命中歌词索引，因此先用多组关键词召回候选，再并发拉取歌词做归一化逐行匹配、评分与提示加权。完整调研结论、评分规则、实测用例与已知限制见 [docs/歌词搜索调研.md](docs/歌词搜索调研.md)。

## 多 Agent 互通

所有 Agent 共用**同一个本地服务、同一份配置、同一个任务队列**，因此 A Agent 启动的下载，B Agent 和网页界面都能实时看到进度并取消。v1.3.0 的播放/试听与 v1.4.0 的 AI 助手对话框都不新增 Agent 工具或 CLI 命令；**1.0.0-beta.2 的播放列表新增 8 个 MCP 工具（10 → 18）与 `playlist-*` CLI 子命令**，并新增 `/api/playlist*` 与 `/api/assistant/confirm` 端点。`/api/library`、`/api/audio`、`/api/lyric?path=`、`/api/stream`、`/api/lyric?rid=` 只读取本地曲库/音频/歌词或代理在线音频流，**不创建任务、不写入文件**。

三种等价入口：

1. **MCP（stdio JSON-RPC，18 个工具）** — 见 [agents/SETUP.md](agents/SETUP.md)
   - `search_album`、`get_album`、`download_album`、`search_song`、`download_song`、`search_lyric`、`get_job_status`、`cancel_job`、`get_config`、`set_out_dir`；1.0.0-beta.2 新增 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`
   - MCP 配置键保持不变（历史兼容键名）：WorkBuddy `kuwo-downloader`，dsh `infinity-music-downloader-mcp`（`serverName: infinity-music-downloader`）。
2. **CLI（`imd.py` / `desktop/kwdl.py`，支持 `--json`）** — 适用于 Codex / dsh / Claude Code 等所有可执行 shell 的 Agent
3. **HTTP API（`127.0.0.1:<port>/api/*`）** — 见 [agents/HTTP_API.md](agents/HTTP_API.md)

仓库根目录的 [AGENTS.md](AGENTS.md) 是给所有 Agent 的统一操作手册；[desktop/AGENT.md](desktop/AGENT.md) 与 `/api/agent/guide` 提供运行时能力自描述。

## 目录地图

```
Infinity-music-downloader/
├── AGENTS.md                  # 所有 Agent 的通用操作手册
├── imd.py                     # 统一 CLI 入口
├── core/
│   ├── CONTRACT.md            # 双端共享协议契约
│   └── vectors.json           # DES 明密文向量（Python ↔ Kotlin 一致性回归）
├── desktop/                   # 当前可用的 Windows 下载、播放与试听源码
│   ├── kuwo_des.py            # 自定义 DES
│   ├── kuwo.py                # 搜索 / 专辑详情 / 歌词搜索 / 直链解析
│   ├── server.py              # HTTP 服务 + Job 引擎 + 本地音频/在线试听代理
│   ├── playlists.py           # 播放列表数据层（playlists.json 原子读写 / 四态 / 回写）
│   ├── playlists.json         # 播放列表运行期数据（运行后生成；不入库、不随仓库）
│   ├── mcp_server.py          # MCP stdio 服务（18 个工具）
│   ├── agent_client.py        # 自动发现/拉起本地服务
│   ├── kwdl.py                # CLI
│   ├── launcher.py            # 可选桌面窗口外壳
│   ├── install.py / uninstall.py
│   ├── 安装.bat / 启动.bat / 卸载.bat
│   ├── AGENT.md / README.md   # Agent 与桌面端说明
│   └── web/
│       ├── index.html         # 单文件深色界面（引用本地 vendor 资源）
│       └── vendor/
│           ├── lrc-file-parser/  # lrc-file-parser v2.5.0（MIT）：lrc-file-parser.min.js / LICENSE
│           └── THIRD_PARTY_NOTICES.md  # 第三方开源组件来源与许可（仅当前组件）
├── android/                   # 未来 Kotlin 工程
├── agents/                    # 各 Agent 配置模板与接口文档
├── docs/                      # 项目总进度（先看它）、决策记录、验收记录、契约/提示词、打包计划
└── _private/                  # 本地私有资料（已 gitignore，不入库、不对外分发）
```

## 输出结构

默认根目录 `E:\Music\InfinityMusicDownloader`，三类任务各自建子文件夹：

```
E:\Music\InfinityMusicDownloader\
├─ 叶惠美 - 周杰伦\                 # 专辑：保留原曲目序号
│  ├─ 01 以父之名 - 周杰伦.flac
│  ├─ 01 以父之名 - 周杰伦.lrc
│  └─ 03 晴天 - 周杰伦.flac
├─ 晴天 - 周杰伦\                   # 单曲：固定 01
│  ├─ 01 晴天 - 周杰伦.flac
│  └─ 01 晴天 - 周杰伦.lrc
└─ 单曲合集\                        # 多曲批量：按提交顺序 01..N
   ├─ 01 晴天 - 周杰伦.flac
   └─ 02 七里香 - 周杰伦.flac
```

- 音频扩展名以服务端实际返回格式为准；请求 FLAC 但无无损时自动降级为 MP3 并在任务中标注。
- 同名 `.lrc` 与音频一起保存；默认跳过已存在文件，可用 `overwrite` 覆盖。
- 曲目级失败不影响其余曲目继续下载。
- **在线试听不写 `out_dir`、不改变输出结构**；只有显式点击「下载此曲」或结果行下载按钮，才会通过现有下载任务落盘。本地播放不改变上述输出结构：本地曲库只是扫描 `out_dir` 下已存在的音频（含其子文件夹）及其同名 `.lrc`。
- 播放列表「下载全部」复用 `kind:"songs"` 引擎：输出到 `<out_root>/<列表名>/01 <歌名> - <歌手>.<ext>`（文件夹=列表名，按列表顺序编号）。

## 后续规划

见 [docs/最终打包计划.md](docs/最终打包计划.md)：先出 Windows 单文件 exe（PyInstaller，须一并打包 `desktop/web/vendor/` 内的 `lrc-file-parser`、`deep-chat` 与 `THIRD_PARTY_NOTICES.md`，以及 `desktop/web/mascot/`；不得打包含 key 的 `config.json`），再做 Android MVP（DES 向量对齐 → 搜索/歌词搜索/下载 → SAF + 前台服务 → WebView + 原生 `<audio>`/`lrc-file-parser` 本地播放与 `/api/stream` 在线试听 → Media3 后台播放），最终用 GitHub Actions 在打 tag 时一键产出双端同版本安装包。
