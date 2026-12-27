# Android 端（待开工）

**Infinity Music Downloader（无限音乐下载器）** 的 Android 端，目标产物：单文件签名 APK `InfinityMusicDownloader-release.apk`，由 GitHub Actions 自动构建，用户直接安装。

> **当前范围说明**：截至 v1.3.0，**仅 Windows 桌面端落地了本地播放与在线试听**；Android 工程尚未开工，本文档记录的是后续 Android 实现方案与移植约定，不代表 Android 端已实现或已验收。**Android 真机/模拟器仍需后续验证**。双端接口契约以 `docs/播放器升级接口契约-v1.3.md` 与 `core/CONTRACT.md` 为准（v1.2 本地端点历史契约见 `docs/播放器接口契约.md`）。

## 产品定位

与 Windows 端保持同一产品定位，五类能力：

1. **音乐搜索与下载**：按歌名/歌手搜索单曲，支持单曲与多选批量下载；搜索结果行内提供「试听」。
2. **专辑搜索与下载**：搜索专辑、查看详情与曲目，整张或勾选下载；每首曲目提供「试听」。
3. **按歌词搜歌名**：输入歌词片段（可加歌名/歌手提示），查看命中歌词行与匹配度并直接试听或下载。
4. **下载管理与配置**：任务队列与进度、取消、跳过已存在、音质降级、下载目录（SAF）、多入口共享状态。
5. **播放与试听（v1.3.0 新增在线试听；本次仅 PC 落地）**：本地曲库播放已存在的本地音频；单曲/专辑/歌词结果行内「试听」经后端代理流式播放（默认 `mp3_128`，可选 `mp3_320`/`flac`；不落盘、不建 Job、不暴露上游直链）；原生 `<audio>` + `PlayerController` + 自绘迷你栏/大面板 + `lrc-file-parser` 歌词同步；试听面板可手动「下载此曲」，与下载队列解耦。

前四类能力在双端语义一致；第五类在 Android 端计划通过复用同一套 Web 前端与歌词引擎实现，详见下文。

接口语义与 Windows 端对齐，参见 `docs/播放器升级接口契约-v1.3.md`、`docs/产品重定位接口契约.md`、`core/CONTRACT.md` 与 `desktop/kuwo.py` 的现有实现。

## 播放与试听：双端复用方案（后续 Android 实现，本次不实现）

### 1. 首选方案：WebView + 本机 `127.0.0.1` HTTP 服务 + 同一套前端

Android 端用 **WebView + 本机 `127.0.0.1` HTTP 服务**承载**同一套 `desktop/web/index.html` + 本地 vendored `lrc-file-parser`**（v2.5.0，MIT，位于 `desktop/web/vendor/lrc-file-parser/`）。v1.3.0 已移除 APlayer（v1.2.0 历史内核），前端播放内核为原生 `<audio>` + `PlayerController` + 自绘 UI；Kotlin 侧实现与 Python 端等价的只读/流式端点：

- `GET /api/audio?path=<相对路径>`：**Range 206**（以及 200/416/HEAD、`Content-Range`、`Accept-Ranges: bytes`、`Content-Length`、按扩展名设置 `Content-Type`），从 SAF 授权的 `ParcelFileDescriptor` **流式读取并支持 seek**（用 `FileInputStream`/`FileChannel` 或 `Os.lseek` 定位，不把大文件读入内存）；路径安全规则与 PC 端一致（相对 `out_dir`/SAF 根、拒绝 `..`、绝对路径、符号链接逃逸、非音频扩展名）。
- `GET|HEAD /api/stream?rid=<rid>&quality=<quality>`（**v1.3.0 在线试听**）：Kotlin 侧移植 DES/直链解析后，由本机后端代理上游音频流；`rid` 必填，`quality` 默认 `mp3_128`、仅允许 `mp3_128`/`mp3_320`/`flac`；支持 Range 200/206/416/HEAD 与 `Content-Range`/`Accept-Ranges`/`Content-Length`；**不落盘、不缓存、不创建 Job、不改任务队列、不暴露上游直链**；解析失败/上游失败返回明确 JSON（400/502），客户端中止时安静结束并关闭上游连接。
- `GET /api/lyric?rid=<rid>`：复用移植后的 `get_lyric` 返回带时间戳 LRC（`200 text/plain; charset=utf-8`；无歌词 200 空串；缺 `rid` 400；上游失败 502）；`GET /api/lyric?path=<相对路径>`：返回本地同名 `.lrc` 的 UTF-8 文本（去 BOM），无歌词返回 200 空串。
- `GET /api/library`：递归列出已授权 SAF 目录内非空音频及同名 `.lrc` 状态，只返回相对路径，字段与 PC 端 `docs/播放器升级接口契约-v1.3.md` 一致。

要点与依据：

- **纯 JS/HTML5，无 Windows API 依赖**：原生 `<audio>` 与 `lrc-file-parser` 均可在 Android WebView（Chromium 内核）直接运行；前端资源全部本地打包（`index.html` + `vendor/lrc-file-parser/` + `THIRD_PARTY_NOTICES.md`），不访问运行时 CDN。PC 端无头 Chromium + 真实后端 8766（v1.3.0）自测 26/26 通过；**真实 WebView2 独立窗口（159.0.4402.78，1184×781）最终验收 50/50 通过**（0 exception / 0 console error / 0 warning / 0 unhandled rejection；本地 MP3/FLAC、206 seek、歌词高亮/点击跳转；在线 `228908` 3.13s 起播且不建 Job/不落盘、`/api/jobs` 0→0、`out_dir` 6→6 不变；390px 无溢出；刷新无残留）。详见 `docs/验收记录-v1.3.0.md`；v1.2.0 的 APlayer 历史见 `docs/验收记录-v1.2.0.md`。上述结果可作为 Chromium/WebView2 兼容性参考，**Android WebView 仍需在真机/模拟器上验证**。
- **WebView 必须开启两项设置**（v1.2 时期 APlayer issue #226「Android WebView 无法播放」的历史教训，自绘原生 `<audio>` 同样建议开启，列为移植必检项）：
  - `setJavaScriptEnabled(true)`
  - `setDomStorageEnabled(true)`
- **音频源必须使用本地 HTTP Range 流**，不要把 SAF 的 `content://` URI 直接塞给 `<audio src>`：WebView 对 `content://` 的 URI 授权传递不可靠，且无法稳定支持 Range seek；由 Kotlin 本机服务把 SAF 文件以 `/api/audio?path=...` 流式暴露，前端只使用本地相对 URL（即 **Range 流替代 `content://`**）。在线试听同理只请求本机 `/api/stream?rid=...`，不直连上游、不暴露上游直链。
- 前端不出现 `E:\` 等 Windows 绝对路径、盘符或 Windows 专属协议；所有资源 URL 一律为本地 HTTP 相对路径（`/api/library`、`/api/audio?path=`、`/api/lyric?path=`、`/api/stream?rid=&quality=`、`/api/lyric?rid=`），为 WebView 复用。
- **响应式窄屏**：自绘迷你栏/大播放面板与曲库弹窗不能写死桌面宽度；390px 宽下无横向溢出，仍可完成打开曲库、试听、播放/暂停、seek、上下曲、音量、展开面板、歌词查看与点击歌词行跳转等操作。
- 明文 HTTP 仅监听 `127.0.0.1`，通过 `network_security_config` 仅对 loopback 放行（Android 9+ 默认禁明文）。
- 页面加载：本机服务直接提供打包进 APK assets 的 `index.html` 与 `vendor/` 静态资源，WebView 指向 `http://127.0.0.1:<port>/`；不加载远程页面。
- 在线试听依赖上游网络与移植后的直链解析；上游失败/无版权时本机 `/api/stream` 返回 502 JSON，前端显示可见错误，不静默失败、不自动转为下载。

### 2. 后台播放与原生增强：`androidx/media`（Media3 / ExoPlayer）

WebView 中的原生 `<audio>` 在 App 退到后台时会被系统挂起，无法后台听歌。若后续版本要求后台播放、通知栏/锁屏控制或 FLAC 兼容兜底，Android 端改用：

- **`androidx/media`（Media3 / ExoPlayer）**：`https://github.com/androidx/media`，**Apache-2.0**，官方维护；稳定版按 Gradle 最新 release 选用。
- 架构：**Media3 播放引擎 + ForegroundService + MediaSession**，网页 UI 通过 **JS Bridge**（`play` / `pause` / `seek` / `load` 等）控制原生引擎，UI 仍可复用同一套自绘前端；本地音频经本机 HTTP Range 流或 Media3 本地数据源读取，在线试听可继续经本机 `/api/stream` 代理或由 Media3 数据源接入（不得在前端暴露上游直链）。
- 这是后续增强方案，**不是本次 v1.3.0 的范围**；v1.3.0 仅 PC 落地。

### 3. 歌词

- WebView 路径下复用 **`lrc-file-parser` v2.5.0（MIT）**（本地 vendor，纯 JS）：本地歌词走 `/api/lyric?path=`，在线歌词走 `/api/lyric?rid=`；无歌词/空串显示「暂无歌词」；逐行高亮与点击歌词行跳转由同一套前端实现。
- 若后续将歌词面板原生化，按 `core/CONTRACT.md` 的 LRC 语义在 Kotlin 自写解析（时间标签、逐行高亮、无歌词降级），无需引入额外第三方库。

### 4. 许可与兼容性清单

| 组件 | 版本 / 许可 | Android 对应 |
|---|---|---|
| lrc-file-parser | v2.5.0 / MIT | 纯 JS/HTML5，WebView 直接复用；`desktop/web/vendor/lrc-file-parser/`（min.js + LICENSE）与 `THIRD_PARTY_NOTICES.md` 随 APK/仓库保留 |
| Media3 / ExoPlayer（后续） | Apache-2.0，官方维护 | 后台播放、通知栏/锁屏、FLAC 兜底 |
| 自研 Kotlin 本机服务 | 本项目代码 | `/api/audio`（Range 206 + SAF 流式 seek）、`/api/stream`（直链解析 + Range 代理，不落盘）、`/api/lyric?rid=`、`/api/lyric?path=`、`/api/library` |

> APlayer v1.10.1（MIT）仅作为 v1.2.0 历史内核记录于 `docs/决策记录.md` 与 `docs/验收记录-v1.2.0.md`；v1.3.0 已移除，不再随仓库/安装包/APK 分发。`desktop/web/vendor/` 仅保留 `lrc-file-parser/` 与 `THIRD_PARTY_NOTICES.md`。

不引入安卓端无法对应的库（如仅 Windows 可用的控件/协议）；若后续新增前端依赖，须同时记录许可证与 Android WebView 兼容性依据。

## 建议技术栈（Android 工程）

- Kotlin + Jetpack Compose + OkHttp/Retrofit + Room（任务队列持久化）
- Foreground Service + 通知栏（后台下载保活）
- SAF `ACTION_OPEN_DOCUMENT_TREE` + 持久化 URI 权限（目录选择，替代 Windows `SHBrowseForFolderW`）
- MediaStore 写入与媒体扫描；`.part` 临时文件与断点续传
- 播放与试听：WebView（启用 JS 与 DOM Storage）+ 本机 loopback HTTP 服务 + 同一套 `desktop/web/index.html` 与 `vendor/lrc-file-parser/`；Kotlin 实现 `/api/stream` 代理；后续后台播放接 Media3 + MediaSession + JS Bridge

## 与 Windows 端的共享资产

- `core/vectors.json`：DES 自定义算法明密文向量，Kotlin 实现必须通过全部用例
- `core/CONTRACT.md`：接口地址、参数、音质降级、命名与错误处理约定；含 `/api/audio` 的 Range、Content-Type、路径安全与 `/api/stream` 的 Range/不落盘/不建 Job 约定（v1.2.0 / v1.3.0 补记）
- `docs/播放器升级接口契约-v1.3.md`：v1.3.0 当前播放器与在线试听契约（`/api/stream`、`/api/lyric?rid=`、`PlayerController`、自绘 UI、`window.__imdPlayer`）
- `docs/播放器接口契约.md`：v1.2.0 本地播放历史契约（`/api/library`、`/api/audio`、`/api/lyric?path=`）
- `docs/产品重定位接口契约.md`：单曲/多曲/专辑任务、歌词搜索结果的字段约定（Android 端数据结构可对齐）
- `desktop/web/index.html` 与 `desktop/web/vendor/lrc-file-parser/`：可在 Android WebView 中复用的同一套前端与歌词引擎（v2.5.0，MIT；许可见 `desktop/web/vendor/THIRD_PARTY_NOTICES.md`）
- `_private/decompiled/src3/Q3.f`：原应用 Android 下载/存储逻辑参考（仅本地，不提交公开仓库）
- `_private/decompiled/src3/Z3.m.java`：自定义 DES 表来源（仅本地参考，Kotlin 需自行干净实现）

## 验收顺序（Android 后续阶段）

1. DES 向量逐条比对 `vectors.json`
2. 搜索歌曲 / 搜索专辑 / 获取详情 / 直链解析
3. 按歌词搜歌名（候选检索 + 歌词归一化匹配与排序）
4. 单曲下载到 SAF 授权目录 + 同名 `.lrc` 歌词
5. 前台服务保活、通知栏进度、取消与 `.part` 清理
6. 多选批量与专辑下载、下载管理（任务列表/进度/取消）与 Compose UI
7. **本地播放**：本机 `/api/audio` 支持 Range 200/206/416/HEAD 并从 SAF `ParcelFileDescriptor` 流式 seek；WebView 开启 `setJavaScriptEnabled(true)` 与 `setDomStorageEnabled(true)`；同一套前端加载本地曲库，原生 `<audio>` 播放 MP3/FLAC、seek、上下曲、音量、`lrc-file-parser` 逐行歌词与点击歌词行跳转；390px 响应式无溢出；不出现 `E:\` 等 Windows 路径，不使用 `content://` 直连 `<audio src>`
8. **在线试听**：本机 `/api/stream` 支持 Range 200/206/416/HEAD、默认 `mp3_128`/可选 `mp3_320`/`flac`、不落盘/不建 Job/不暴露直链、上游失败 502 JSON；结果行内「试听」经 `/api/stream` 与 `/api/lyric?rid=` 起播；试听期间任务数与 SAF 目录文件不变；手动「下载此曲」才创建单曲下载任务；快速切歌无未捕获异常
9. （后续增强）Media3 + ForegroundService + MediaSession + JS Bridge 后台播放
10. GitHub Actions `assembleRelease` 自动签名出 APK

## 本次 v1.3.0 明确不实现

- Android 工程代码、APK 构建与真机/模拟器验收均不在本次范围；本次仅 PC 端落地在线试听与自绘播放器。
- 不实现 Android 后台播放（Media3/MediaSession）、通知栏控制；仅记录为后续方案。
- 不新增 Android 专属 MCP 工具或 CLI 命令；双端均保持 MCP 10 个工具，CLI 无新增命令。
- Android WebView 的 `/api/stream` 代理、SAF 流式 seek、`lrc-file-parser` 与原生 `<audio>` 兼容性均需后续真机验证。
