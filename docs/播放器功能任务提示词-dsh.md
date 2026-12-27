# 简易播放界面 · 给 dsh 的任务提示词

> 复制以下内容发给 dsh 执行。

---

## 角色与工作目录

你是 `Infinity Music Downloader（无限音乐下载器）` 的开发 Agent（dsh）。
工作目录：`F:/Infinity-music-downloader`。
开工前依次阅读：`AGENTS.md`、`README.md`、`docs/决策记录.md`、`docs/产品重定位接口契约.md`、`docs/验收记录-v1.1.0.md`、`docs/最终打包计划.md`。

当前状态：v1.1.0 已完成产品重定位并通过验收（四类能力：单曲搜索/下载、专辑搜索/下载、按歌词搜歌名、下载管理与配置；本地服务 `127.0.0.1:8766`，A 方案独立窗口 `python desktop/server.py --desktop`）。本次任务是在此基础上**新增一个简易播放界面**，不改动已有四类能力的既有行为。

## 一、目标

在现有深色 UI 中增加「播放」能力，支持**两类音源**：
1. **本地播放**：播放 `out_dir` 下已存在的音乐（MP3 / FLAC）；
2. **在线试听**：播放搜索/专辑/歌词结果中的歌曲直链，**由后端代理流式输出，不落盘、不创建下载任务**。

同步显示歌词（本地 `.lrc` 或在线 `get_lyric()`），支持播放/暂停、进度拖动、上一首/下一首、音量、播放列表。不要做成独立新应用，也不要引入重型前端框架。

**本版范围收紧**：在线试听是「边听边流式播放」，**不触发歌曲下载、不写音频文件、不改任务队列**，也不做「下载完成后自动加入播放列表」的队列联动（留到后续版本）；验收阶段不发起下载任务。

## 二、推荐直接引入的开源项目（已在 GitHub 核实）

| 定位 | 项目 | 版本 / 许可证 | 静态文件 | 用途与接入方式 |
|---|---|---|---|---|
| **首选播放器** | `https://github.com/DIYgod/APlayer` | v1.10.1 / **MIT** | `dist/APlayer.min.js`（59,325 B）+ `dist/APlayer.min.css`（12,528 B） | 纯静态 HTML5 音乐播放器，自带播放列表、进度/音量、LRC 歌词同步、封面与主题色。`new APlayer({container, audio:[{name, artist, url, cover, lrc}], theme:'#...'})`。**vendor 到本地 `desktop/web/vendor/aplayer/`，不要依赖运行时 CDN**（离线与单文件 exe 打包需要）。 |
| **备选歌词引擎** | `https://github.com/lyswhut/lrc-file-parser` | v2.5.0 / **MIT** | `dist/lrc-file-parser.min.js`（9,424 B） | 若决定自绘歌词面板而非使用 APlayer 内置歌词，用它解析 LRC 并按 `audio.currentTime` 同步高亮。同样 vendor 到本地。 |
| **后续增强（本次不做）** | `https://github.com/katspaugh/wavesurfer.js` | **BSD-3-Clause** | ESM 构建 | 波形可视化与精准 seek；体积和复杂度更高，留作 v1.3 增强，首版不引入。 |

**明确排除**：`sampotts/plyr`（MIT，但官方已标记 Deprecated in favour of Video.js 10，只做安全更新）、`mediaelement/mediaelement`（视频向、较重）、`serversideup/amplitudejs`（MIT 但需完全自绘 UI）。

**版权合规**：vendor 上述文件时保留其 LICENSE 与版权头，在 `DISCLAIMER.md` 或 `desktop/web/vendor/THIRD_PARTY_NOTICES.md` 中列出项目名、版本、许可证与原始仓库地址；混淆/压缩文件不要删掉头部许可注释。

## 三、实现方案要点

### 1. 后端：本地音频流端点（纯标准库）

在 `desktop/server.py` 新增（保持核心仅依赖 Python 标准库）：

- `GET /api/audio?path=<相对路径>`：流式返回本地已存在音频。
  - **路径安全**：先 `os.path.abspath` 规范化，必须位于 `load_config()["out_dir"]` 根目录下，防 `..` 目录穿越；不存在或非音频扩展名返回 404/400。
  - **支持 HTTP Range**（`Range: bytes=start-end` → 206 Partial Content + `Content-Range` / `Accept-Ranges: bytes` / `Content-Length`），否则 WebView2 里拖动进度条无法 seek。
  - `Content-Type` 按扩展名：`mp3 → audio/mpeg`、`flac → audio/flac`、`m4a → audio/mp4`、`ogg → audio/ogg`、`wav → audio/wav`、`aac → audio/aac`。
- `GET /api/lyric?path=<相对路径>`：返回同名 `.lrc` 文本（`text/plain; charset=utf-8`），供歌词面板/APlayer 使用；无歌词返回空串而非 404。
- `GET /api/stream?rid=<rid>&quality=mp3_128`（在线试听，**不落盘、不建 Job**）：
  - 复用 `desktop/kuwo.py` 现有 `resolve_track_url()` / `get_download_url()` 解析直链，由后端转发音频字节流；**不要把上游直链裸传给前端**（避免跨域、UA/Referer 防盗链与 WebView 限制）。
  - 同样支持 HTTP Range 206（`Range` → `206` + `Content-Range` / `Accept-Ranges` / `Content-Length`），保证在线试听可拖进度条。
  - 默认 `quality=mp3_128` 节省流量，允许 `mp3_320` / `flac`；上游失败、无效 rid（`bitrate < 16` 占位音频）时返回明确错误 JSON，不播放损坏音频。
  - 带超时与连接关闭清理，避免半开连接堆积。
- `GET /api/lyric?rid=<rid>`：复用 `kuwo.get_lyric()` 返回 LRC 文本（与按 path 读取本地 `.lrc` 的重载区分），供在线试听同步歌词。
- `GET /api/library`（可选，推荐）：列出 `out_dir` 下已存在的音频及其同名 `.lrc` 存在性，供「本地曲库」直接选歌播放；只列出音频文件，不暴露其他目录项。
- 在 `/api/agent/guide` 的 `endpoints` 中登记新端点；`agents/HTTP_API.md`、`AGENTS.md`、`desktop/AGENT.md` 同步。

### 2. 前端：单文件深色 UI 内集成

- 在 `desktop/web/index.html` 引入本地 `vendor/aplayer/APlayer.min.css` 与 `APlayer.min.js`，按现有深色主题调整 APlayer 主题色与停靠方式（如底部常驻迷你栏 + 可展开播放面板，或侧边抽屉），不破坏现有搜索/详情/任务抽屉/目录弹窗/Agent 弹窗。
- 播放列表来源两条，**均与下载队列解耦**：
  1. **本地曲库**：从 `out_dir` 已存在音频（`GET /api/library`）一键「播放」，加载同名 `.lrc`；
  2. **在线试听**：在单曲/专辑/歌词搜索结果行内提供「试听」按钮，走 `/api/stream?rid=...` + `/api/lyric?rid=...`，**只流式播放、不落盘、不创建下载任务**；正在试听时可一键转为下载（跳转现有下载入口，本版不做自动联动）。
- **封装一层薄的 `PlayerController`**（`load / play / pause / next / prev / seek / setVolume / getState / onEvent`），UI 只调用这层接口，不直接操作 APlayer 实例或 `<audio>` DOM。这样后期精细设计 UI 时，可以只换表现层或替换播放内核而不动后端与播放列表逻辑。
- 切换搜索模式或关闭窗口时播放器状态处理自然（不出现孤儿 `<audio>`）；「下载完成后自动加入播放列表」的队列联动留待后续版本。
- **FLAC 兼容验证**：APlayer 文档只列 MP3/WAV/Ogg 等格式，Chromium/WebView2 原生 `<audio>` 支持 FLAC，但 APlayer 的格式判断可能拦 FLAC。实测 `01 晴天 - 周杰伦.flac` 在真实 WebView2 窗口能否播放；若被拦，改用原生 `<audio>` + 自绘控件（可配合 `lrc-file-parser`），或仅对 FLAC 走原生回退，不要静默失败。

### 3. 打包与文档

- 更新 `docs/最终打包计划.md`：PyInstaller `desktop.spec` 需把 `web/vendor/` 一并打包并兼容 `sys._MEIPASS`。
- 新增 `desktop/web/vendor/THIRD_PARTY_NOTICES.md`，列出 APlayer / lrc-file-parser（若引入）的许可与来源。
- `README.md`、`AGENTS.md`、`docs/决策记录.md` 增加「本地播放」能力说明；Android 阶段前端可复用，需在 `core/CONTRACT.md` 补记 `/api/audio` 的 Range 与路径安全约定。

## 四、安卓端对应方案（本次不实现，但架构必须为移植留好接口）

播放器是本项目的重大跨端能力，**每个引入的开源库都要确认安卓端有明确对应方案**，不允许做出只能在 Windows 上跑的耦合设计。

### 1. 首选：双端共用 Web 播放层（APlayer / lrc-file-parser 直接复用）

Android 端用 **WebView + 本机 `127.0.0.1` HTTP 服务**承载**同一套 `desktop/web/index.html` + vendor 的 APlayer**，Kotlin 实现等价的 `/api/audio`（Range 206、从 SAF 授权的 `ParcelFileDescriptor` 流式读取并支持 seek）、`/api/stream`（复用移植后的 DES/直链解析做 Range 代理，不落盘）与 `/api/lyric`。

- APlayer 与 `lrc-file-parser` 都是纯 JS/HTML5，不依赖 Windows API；Android WebView 基于 Chromium，可直接运行。
- **已核实的历史坑**：APlayer issue #226（Android WebView 无法播放）的解决办法是 WebView 必须开启 `setJavaScriptEnabled(true)` 与 `setDomStorageEnabled(true)`。把这条写进 `android/README.md` 作为移植检查项。
- 音频来源必须用本地 HTTP Range 流，不要把 SAF 的 `content://` URI 直接塞给 `<audio src>`（WebView 对 URI 授权传递不可靠）；也不要让前端出现 `E:\` 之类 Windows 绝对路径或 Windows 专属协议。
- `core/CONTRACT.md` 补记 `/api/audio`、`/api/stream` 的 Range、Content-Type、路径安全与「不落盘」契约，作为 Python 与 Kotlin 双端对齐依据。

### 2. 安卓原生替代 / 增强：`androidx/media`（Media3 / ExoPlayer）

- 仓库：`https://github.com/androidx/media`，**Apache-2.0**，官方维护（最新发布线 `1.12.0-rc02`，稳定版按 Gradle 最新 release 选用）。
- 用途：**后台播放 + 通知栏/锁屏控制 + FLAC 兼容兜底**。WebView 里的 APlayer 在 App 退到后台时会被系统挂起，无法后台听歌；若后续要求后台播放，Android 端改用 Media3 + ForegroundService + MediaSession，网页 UI 通过 JS Bridge（`play/pause/seek/load`）控制原生引擎，UI 仍可复用。
- 歌词引擎若要原生化，按 `core/CONTRACT.md` 的 LRC 语义在 Kotlin 自写解析即可（无需引入额外库）；`lrc-file-parser` 在 WebView 路径下可直接继续用。

### 3. 本次任务对安卓端的具体要求

1. 前端播放器 UI 做成**响应式**，窄屏也能正常操作，不能写死桌面宽度；不要引用任何 Windows 专属 API。
2. `/api/audio` 的路径安全与 Range 行为写进 `core/CONTRACT.md`，供 Kotlin 实现对照。
3. 在 `android/README.md` 记录上述双端对应方案（APlayer/WebView + Media3 兜底、WebView 两项必开设置、Range 替代 `content://`）。
4. 不引入安卓端无法对应的库；若坚持要用新的前端依赖，必须在提示词里同时给出其许可证与 Android WebView 兼容性依据。

## 五、硬约束

1. `desktop/kuwo.py`、`kuwo_des.py`、`server.py` 核心仍**仅依赖 Python 标准库**；前端资源全部本地 vendor，不访问运行时 CDN。
2. 所有 Agent 与网页共用同一个本地服务、配置与任务队列，端口自动发现（先 `python imd.py ping --json`），不得另起后端。
3. 目录选择继续用 `SHBrowseForFolderW`，禁用子线程 `tkinter.filedialog`。
4. 路径安全必须有自动化测试覆盖（`..` 穿越、指向 `out_dir` 外的绝对路径、非音频扩展名）。
5. **并发编辑互斥**：同一时刻不得有两个 Agent 写同一个文件；动手前确认无人编辑目标文件，完成后报出改动文件清单。
6. `_private/`（原 APK、反编译产物、逆向资料）禁止提交、禁止在公开回复中引用代码；`git status` 不得出现 `_private/`、`config.json`、`logs/`。

## 六、验收标准

1. `python -m py_compile` 与前端脚本语法检查通过；现有 `tests/` 全部通过并补充 Range / 路径安全测试。
2. 真实独立窗口 `python desktop/server.py --desktop` 验收：无 JS exception / console error，播放器与现有四类能力共存不互相干扰。
3. 用现有本地样本实测播放一首 MP3 与一首 FLAC（**不发起新下载**）：可播放/暂停、拖动进度条 seek 生效（206 Range）、音量可调、歌词随进度高亮。
4. **在线试听实测**：在搜索结果中点「试听」一首（可用已有 rid，如 `228908 晴天`），确认通过 `/api/stream` 流式播放、可 seek、歌词同步，且**下载任务数不变、`out_dir` 无新文件落盘**。
5. 实测播放列表：至少 2 首本地曲目可上一首/下一首切换；**本版不验收下载联动**（下载完成后加入列表留给后续版本）。
6. 路径安全测试：`GET /api/audio?path=..\\..\\Windows\\...`、`/api/audio?path=E:\\Apps\\...` 等非 `out_dir` 路径全部被拒绝。
7. `desktop/web/vendor/` 含第三方许可声明；`git status` 不含 `_private/`、`config.json`、`logs/`。
