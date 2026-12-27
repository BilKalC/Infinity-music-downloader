# 播放器升级（v1.3）增量任务提示词 · 给 dsh

> 复制以下内容发给 dsh 执行。本任务是对 v1.2.0 的**增量升级**，不是重写。

---

## 角色与工作目录

你是 `Infinity Music Downloader（无限音乐下载器）` 的开发 Agent（dsh）。
工作目录：`F:/Infinity-music-downloader`。
开工前阅读：`AGENTS.md`、`docs/决策记录.md` 第 11 条、`docs/播放器功能任务提示词-dsh.md`（历史背景，本提示词为准）、`desktop/AGENT.md`、`docs/最终打包计划.md`。

当前状态：`v1.2.0` 已实现基于 `DIYgod/APlayer` 的本地曲库播放（`/api/library`、`/api/audio`、`/api/lyric`、自定义 dock、native `<audio>` FLAC 回退、`window.__imdPlayer` 诊断接口、`tests/test_player_api.py`）。

## 一、为什么要升级（明确变更原因）

1. **缺在线试听**：v1.2.0 只播本地已存在音频，用户希望搜索/专辑/歌词结果能直接在线试听（流式播放，不下载、不落盘）。
2. **后期要高度定制外观**：APlayer 1.10.1 的 DOM 与 CSS 结构固定，不适合黑胶唱片、逐行歌词动效、自定义进度/波形等深度定制；v1.2.0 中已出现的 `nativeAudioFallback` 正说明这套内核迟早要被替换。

**结论：移除 APlayer 作为播放内核，改为原生 `<audio>` + 自绘交互 + `lrc-file-parser`；同时补在线试听。** 现有后端流服务、路径安全、测试与自定义 dock 容器全部保留复用，不推倒重来。

## 二、开源项目选型（已核实）

| 用途 | 项目 | 版本 / 许可 | 文件 | 说明 |
|---|---|---|---|---|
| **歌词解析与同步** | `https://github.com/lyswhut/lrc-file-parser` | v2.5.0 / **MIT** | `dist/lrc-file-parser.min.js`（9,424 B） | vendor 到 `desktop/web/vendor/lrc-file-parser/`，保留 LICENSE；用于解析 LRC 并按 `audio.currentTime` 逐行高亮 |
| **移除** | `DIYgod/APlayer` | v1.10.1 / MIT | — | 删除 `desktop/web/vendor/aplayer/`，移除 `index.html` 中的 `APlayer.min.css` / `APlayer.min.js` 引用及 `THIRD_PARTY_NOTICES.md` 对应条目；保留其 LICENSE 历史记录于文档即可 |

播放内核用浏览器原生 `<audio>`：Chromium / WebView2 原生支持 MP3 与 FLAC，避免 APlayer 的格式判断拦截，且控件与动画完全可自绘。

## 三、后端增量（纯 Python 标准库）

保留 `/api/library`、`/api/audio?path=`、`/api/lyric?path=` 及其 Range 206、路径安全、测试不变，新增：

1. `GET /api/stream?rid=<rid>&quality=mp3_128`：在线试听代理。
   - 复用 `desktop/kuwo.py` 的 `resolve_track_url()` / `get_download_url()` 解析直链；**由后端代理音频字节流，不把上游直链裸露给前端**（跨域、UA/Referer 防盗链、WebView 限制）。
   - 支持 HTTP Range 206（`Range` → `206` + `Content-Range` / `Accept-Ranges` / `Content-Length`），保证在线试听可 seek。
   - 默认 `mp3_128` 省流量，允许 `mp3_320` / `flac`；无效 rid（`bitrate < 16` 占位音频）、上游失败返回明确错误 JSON，不写盘、不创建 Job；带超时与连接关闭清理。
2. `GET /api/lyric?rid=<rid>`：复用 `kuwo.get_lyric()` 返回 LRC 文本；与现有 `?path=` 分支明确区分。
3. 在 `/api/agent/guide` 的 `endpoints` 登记新端点；同步 `agents/HTTP_API.md`、`desktop/AGENT.md`、`AGENTS.md`、`core/CONTRACT.md`（补记 `/api/stream` 的 Range、Content-Type、「不落盘不建 Job」契约）。

## 四、前端增量（自绘播放器）

1. **删除 APlayer 依赖**，以原生 `<audio>` 作为唯一播放内核；`PlayerController` 统一封装 `load / play / pause / next / prev / seek / setVolume / getState / onEvent`，UI 只调用这层接口。
2. **播放列表两类音源，均与下载队列解耦**：
   - 本地曲库：`GET /api/library` → `/api/audio?path=` + `/api/lyric?path=`；
   - 在线试听：单曲 / 专辑 / 歌词搜索结果行内「试听」→ `/api/stream?rid=` + `/api/lyric?rid=`；**不落盘、不建下载任务、不做下载完成自动入列表**（留后续版本）。
3. **为高度定制留足扩展点**：
   - 底部迷你栏（封面、歌名/歌手、播放/暂停、上一首/下一首、进度、音量）+ 可展开的全屏/大播放面板（封面、逐行滚动歌词、主题色、动效插槽）；
   - 所有颜色与尺寸走现有 CSS 变量，响应式适配窄屏（为 Android WebView 复用做准备）；
   - 歌词高亮由 `lrc-file-parser` 驱动，与 `audio.currentTime` 同步，支持点击歌词行跳转。
4. **保留并扩展 `window.__imdPlayer` 诊断接口**（去掉 `aplayerAudioElements` 等 APlayer 专属字段，新增 `engine: 'native'`、`onlinePlaying` 等），不影响现有 `tests/test_player_api.py` 的通过条件。
5. 处理快速切歌/拖动/关闭窗口时的 `audio.play()` Promise rejection 与孤儿 `<audio>` 清理（沿用 v1.2.0 已踩过的坑）。

## 五、安卓端对应（本次不实现，保持架构对齐）

- WebView + Kotlin 本地 HTTP 服务承载同一套 `web/index.html` 与 `lrc-file-parser`；Kotlin 实现等价 `/api/audio`（SAF `ParcelFileDescriptor` Range 流）、`/api/stream`（移植后的 DES/直链解析 + Range 代理）、`/api/lyric`。
- WebView 必开 `setJavaScriptEnabled(true)` 与 `setDomStorageEnabled(true)`（APlayer issue #226 的教训，自绘 `<audio>` 同样建议开启）。
- 若后续要求后台播放与通知栏控制，Android 接 `androidx/media`（Media3 / ExoPlayer，Apache-2.0）+ ForegroundService，由 JS Bridge 驱动，自绘 UI 仍可复用。

## 六、硬约束

1. 核心 Python 仅依赖标准库；前端资源全部本地 vendor，无运行时 CDN。
2. 多 Agent 与网页共用同一本地服务与端口自动发现，不起第二个后端。
3. 目录选择继续用 `SHBrowseForFolderW`，禁用子线程 `tkinter.filedialog`。
4. `/api/audio` 与 `/api/stream` 都要有 Range 与错误处理自动化测试；`/api/audio` 路径安全测试保持通过。
5. 并发编辑互斥；`_private/` 禁提交，`git status` 不含 `_private/`、`config.json`、`logs/`、`desktop/web/vendor/aplayer/`。

## 七、验收标准

1. `python -m py_compile`、前端语法检查通过；`tests/` 原有测试全部通过，新增 `/api/stream` 与在线试听相关测试。
2. `desktop/web/vendor/` 无 APlayer 残留，含 `lrc-file-parser` 的 LICENSE 与更新后的 `THIRD_PARTY_NOTICES.md`。
3. 真实独立窗口 `python desktop/server.py --desktop`：无 JS exception / console error，播放内核为原生 `<audio>`（`window.__imdPlayer.engine === 'native'`）。
4. 本地播放实测：用现有样本播一首 MP3 与一首 FLAC，播放/暂停、206 Range seek、音量、歌词逐行高亮、点击歌词行跳转均正常。
5. 在线试听实测（**不必听完，播约 3 秒确认有声音即停**）：在搜索结果点「试听」一首（可用已有 rid `228908 晴天`），确认通过 `/api/stream` 起播、约 3 秒内有音频输出且无 JS / 网络报错，随后立即暂停/停止；Range seek 与歌词同步由自动化测试覆盖即可，不要求整曲播放或长时间试听。**同时确认下载任务数不变、`out_dir` 无新文件落盘。**
6. 播放列表实测：本地曲目与在线试听曲目均可上一首/下一首切换；快速切歌无未捕获 Promise 异常。
7. `git status` 不含 `_private/`、`config.json`、`logs/`。
