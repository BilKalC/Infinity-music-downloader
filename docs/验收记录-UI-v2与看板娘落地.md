# 验收记录 · UI v2 与看板娘落地（2026-12-27）

> 范围：把 `design/mascot/06_ui/` 已验收的 UI v2 与看板娘设计接入 `desktop/web/`，并完成
> 静态/契约、无头 Chrome、真实 WebView2 独立窗口的验证。**本记录不包含打包产物与版本发布**（见后续阶段）。
> 看板：`ui-delivery-release`；设计映射与偏差见 [设计落地对照表.md](设计落地对照表.md)。

## 1. 环境

| 项 | 值 |
|---|---|
| 仓库 | `F:\Infinity-music-downloader` |
| 系统 | Windows，桌面交互会话（CUA `sessionLocked=false`） |
| 无头 Chrome | `C:\Program Files\Google\Chrome\Application\chrome.exe`（`--headless=new --enable-gpu`，CDP `Emulation.setDeviceMetricsOverride`） |
| 真实 WebView2 | pywebview 窗口，1184×781 视口，UA `Chrome/159.0.0.0 … Edg/159.0.0.0`，`navigator.userAgentData` ∈ {Microsoft Edge WebView2 159, Chromium 159, Microsoft Edge 159}（经 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333` 附着本次验收自己启动的窗口） |
| 无头测试服务 | 仓库 `desktop/server.py` 隔离实例 `http://127.0.0.1:8790`：临时 config + 临时 playlists 副本，`out_dir` 只读指向 `E:\Music\InfinityMusicDownloader`；脚本 `task-progress/_inputs/serve_ui_test.py` |
| WebView2 测试服务 | `python desktop/server.py --port 8791 --desktop`（用仓库 `desktop/config.json`，端口参数 8791 与 base 相同，不改写 config；与安装端 8766 并存） |

## 2. 本轮改动（代码）

| 文件 | 说明 |
|---|---|
| `desktop/web/ui-v2/**`（72 文件 ≈ 6.5 MB） | 设计资产：`tokens.css` / `glass.css` / `fluid.js` / `ui-v2.css` / `ui-v2.js`、42 设计图标、5 壁纸、`mascot_stage.png`、4 态徽章、app 图标、`empty_state_neutral.png`、`vendor/liquid-glass/{tokens.css,refraction.js,LICENSE}` |
| `desktop/web/ui-v2/ui-v2.css` | v2 外壳 + 组件样式（侧栏/顶栏胶囊/壁纸层/各视图/抽屉/播放器/看板娘 art 类）；覆盖宽 1184×781 与窄 390×844 |
| `desktop/web/ui-v2/ui-v2.js` | v2 控制器：外观持久化（`localStorage['imd.ui.v2']`）、导航（调用既有按钮）、壁纸抽屉、设置面板、侧栏状态镜像、封面取色；**不改业务 API** |
| `desktop/web/mascot/renderer_art.js` | 看板娘定稿渲染器 `id:'art'`：`mascot_stage.png` + 4 态徽章；`apply` 写 `data-mascot-cue`；图片失败回落 `window.__IMDMascotPlaceholderRenderer`；无网络/RAF/定时器/canvas |
| `desktop/web/index.html` | `data-theme=dark data-glass=standard data-flow=on`；接入 v2 样式/脚本（vendor tokens → 旧 `<style>` → tokens → glass → ui-v2.css）；`.app.ui-v2` 外壳（侧栏、壁纸层、唯一背景 `<canvas class="fluid">`、主/窄壁纸）；胶囊顶栏；壁纸抽屉、设置面板、scrim；播放器 `.pp-ambient`；AI 抽屉 `.assistant-face-cap`；emoji/符号 → `ico-mask`/文字；业务 ID 全部保留 |
| `desktop/server.py` | 新增只读 `/ui-v2/<rel>` 静态路由（`_resolve_ui_v2_file`，复用 `VENDOR_MIME` 白名单 + 路径防穿越） |
| `desktop/install.py` | `APP_FILES` 增 `web/mascot/renderer_art.js`；`APP_DIRS = ["web/ui-v2"]`，`copy_app` 整目录复制 |
| `desktop/web/vendor/THIRD_PARTY_NOTICES.md` | 新增 liquid-glass-skill（MIT，3 文件 sha256） |
| `tests/test_mascot_contract.py` | 契约 v1.3 口径：`index.html` 仅 1 个背景 `<canvas class="fluid">`；`mascot/*.js` 与 stage 子树仍无 canvas；允许并引用 `renderer_art.js` |
| `tests/test_ui_v2.py`（新增 8 用例） | v2 资产/接线顺序、外部资源检查、art 渲染器契约、安装清单/notices、`/ui-v2/<rel>` MIME/404/穿越拒绝、`/mascot/renderer_art.js` 可 GET |

文档：`docs/设计落地对照表.md`（19 屏映射 + 10 条落地决定 + 已知简化）、`docs/对话框与看板娘预留契约.md` v1.3（§13 背景 canvas 例外 + art 渲染器）、`AGENTS.md`、`docs/项目总进度.md`（本条交接口径）。

## 3. 自动化结果

### 3.1 单元测试

```
python -m unittest discover -s tests
→ Ran 161 tests … OK   （原 153 + test_ui_v2.py 8；test_mascot_contract 已按 v1.3 更新）
```
日志：`task-progress/_inputs/unittest-full.log`（退出码 0）。

### 3.2 JS 语法 / 静态复核

- `node --check`：主内联脚本 + `ui-v2/ui-v2.js`、`ui-v2/fluid.js`、`vendor/liquid-glass/refraction.js`、`mascot_bus.js`、`renderer_placeholder.js`、`renderer_art.js` 全部通过。
- `ui-v2.css` `url()` 引用 65 处，缺失 0；`ui-v2.js` 资产引用 8 处全部存在；`index.html` 外部 `src/href` 为 0（无 CDN）。
- `index.html` 内 emoji/裸符号扫描：0 行（设计禁用区段），替换为 `ico-mask` 或文字。
- 无头 Chrome 中 `window.__imdMascot.renderer === 'art'`、`data-mascot-renderer="art"`、stage 无 canvas、`canvas.fluid` 为唯一 canvas。

### 3.3 无头 Chrome（真实后端）—— 32/32 通过

脚本 `task-progress/_inputs/ui-v2-verify.mjs`；报告 `verify-report.json`；截图 `shots/01–28`。
覆盖：1184×781 与 390×844 的搜索首屏、壁纸抽屉、任务抽屉、曲库（真实 5 首）、播放列表（真实 12 首）、
AI 抽屉、设置面板、专辑/歌词模式、真实单曲搜索（12 行）、真实专辑搜索 + 专辑详情、空状态（同 stateCard DOM 渲染）、
大播放面板（先点本地曲库「播放」再展开）、窄版菜单滑入、窄版全部抽屉、窄版播放面板。

关键断言：横向溢出全部 0；标题字号 36/34px；侧栏 236px；壁纸只在搜索·单曲视图显示；壁纸抽屉底部按钮在两种视口内可见；
`deep-chat` host 边框已去除；无 console error / 无未处理异常 / 无失败请求 / 无 ≥400 响应；本地 UI 资产缺失 0。

### 3.4 真实 WebView2 独立窗口 —— 22/22 通过

脚本 `task-progress/_inputs/ui-v2-webview2-verify.mjs`；报告 `webview2-report.json`；截图 `shots/wv2-*.png`。
视口 1184×781、DPR 1；`Microsoft Edge WebView2 159 / Chromium 159`。通过项：

- UA / viewport / `data-theme=dark` `data-glass=standard` `data-flow=on` / 侧栏 236px / search 壁纸显示 / 横向溢出 0；
- `window.__imdMascot.renderer='art'`、stage `data-mascot-renderer="art"`、立绘与徽章 `naturalWidth>0`；唯一 canvas 为背景 `canvas.fluid`；
- 壁纸抽屉：改「压暗 45%」+「清透」→ CSS 变量 `--ui-dim=.45`、`data-glass=clear` → 刷新后从 `localStorage` 恢复 → 「恢复默认」回 `standard/.35`；
- AI 抽屉打开，舞台渲染器 `art`；本地曲库 5 行、点击本地播放 `#playerDock` 可见且 `#playerAudio` 正在播放（`paused=false`，时长 320.2s）、大播放面板可打开；
- 真实单曲搜索 12 行、任务抽屉可打开；**0 console error / 0 exception**；本地资产缺失 0。
- 注：WebView2 窗口最小宽度 900，390px 窄版只在无头 Chrome 验证；窗口截图由 `Page.captureScreenshot` 从本次验收自己的窗口采集。

## 4. 截图清单（`task-progress/ui-delivery-release/shots/`）

宽 1184×781：`01-wide-search`、`02-wide-wallpaper`、`03-wide-tasks`、`04-wide-library`、`05-wide-playlists`、
`06-wide-ai`、`07-wide-settings`、`08-wide-search-album`、`09-wide-search-lyric`、`10-wide-search-results`、
`10b-wide-empty-state`、`11-wide-album-results`、`12-wide-album-detail`、`13-wide-player-panel`。

窄 390×844：`20-narrow-search`、`21-narrow-nav-open`、`22-narrow-tasks`、`23-narrow-library`、
`24-narrow-playlists`、`25-narrow-ai`、`26-narrow-settings`、`27-narrow-wallpaper`、`28-narrow-player-panel`。

WebView2：`wv2-01-search`、`wv2-02-wallpaper`、`wv2-03-persisted`、`wv2-04-ai`、`wv2-05-library`、
`wv2-06-player-panel`、`wv2-07-song-results`、`wv2-08-tasks`。

## 5. 已知边界 / 未验证

- 390px 窄版只在无头 Chrome 通过（WebView2 窗口 min 900，未强行改窗口尺寸）。
- WebView2 验证未发送 AI 对话、未新建下载任务（只打开面板/搜索/播放既有本地曲目）；AI/下载后端接口由既有单测覆盖，本轮未改业务逻辑。
- WebView2 的 GPU 折射观感与帧率未重新测（设计阶段数据见 `design/mascot/06_ui/`；本轮验证 DOM 结构与视觉截图）。
- 2× DPR 壁纸清晰度未测（本轮视口 DPR 1）。
- 打包（PyInstaller）与发布未包含在本记录：后续阶段验证后另记。
- 测试只用临时 config/playlists，未改动用户真实曲库文件与安装端 `config.json`。

## 6. Windows 打包与冻结态验收（阶段 package，2026-12-27）

### 6.1 产物（`dist/`，不入库）

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `InfinityMusicDownloader.exe` | 18,545,903 B | `20c5f3ab02ed4296ced0ea2c8d7c42035f557022dc5efdaf1e8d02b3d9a042d2` |
| `InfinityMusicDownloader-portable.zip` | 18,324,368 B | `45a16b7c38d992a1edcb73023c14f7bc874b47295f366734a246e07fb0645b4c` |
| `InfinityMusicDownloader.exe.config` | 431 B | pythonnet/.NET 加载配置 |
| `SHA256SUMS.txt` | — | 上述两行的 sha256sum 格式 |

便携 zip 根为 `InfinityMusicDownloader-portable/`，含 exe、`InfinityMusicDownloader.exe.config`、`启动.bat`、`使用说明.txt`、`THIRD_PARTY_NOTICES.md`；解压后运行 `启动.bat`（或直接双击 exe）。

### 6.2 打包实现

- **`desktop.spec`**：入口 `desktop/server.py`，`datas` 打 `web/index.html`、`web/vendor/`、`web/mascot/`、`web/ui-v2/`（相对 `sys._MEIPASS/web/...`）；`hiddenimports` 含 `playlists`、`covers`、`launcher` 与 pywebview 的 winforms/edgechromium 后端（动态导入）；onefile、`console=False`。
- **冻结态路径（`desktop/server.py`）**：`sys.frozen` 时 `WEB_DIR = sys._MEIPASS/web`，`DATA_DIR = %APPDATA%/InfinityMusicDownloader`（写入失败回退 exe 目录）；`CONFIG_PATH`/`LOG_DIR`/`playlists.json`/`cover_cache` 全部落在 `DATA_DIR`（`playlist_store.PLAYLISTS_PATH`、`covers.COVER_CACHE_DIR` 同步）；开发态行为不变。
- **冻结 exe 默认窗口**：`sys.frozen` 且无 `--no-open/--open/--desktop` 参数时默认 `--desktop`（双击即 A 方案 WebView2 窗口，探测到已有实例则复用并打开窗口）；源码态 `python desktop/server.py` 仍只起服务。
- **`desktop/InfinityMusicDownloader.exe.config`**：`loadFromRemoteSources enabled=true`，修复冻结态 pywebview/pythonnet 报 `Failed to resolve Python.Runtime.Loader.Initialize from …pythonnet\runtime\Python.Runtime.dll` 的问题（加本文件前实测失败，加后 WebView2 窗口正常启动）。
- **本机火绒对 onefile 解压目录的拦截**：PyInstaller 6.22.3 默认在系统 TEMP（E:\Temp 或 %LOCALAPPDATA%\Temp）建 `_MEI…`；本机被拦截，连最小 hello onefile 都报 `Could not create temporary directory!`（已用 bootloader debug 构建确认失败点在 `CreateDirectoryW`）。在 `desktop.spec` 设 `runtime_tmpdir="."` 后正常（解压目录 = 启动时当前工作目录）；`启动.bat` 先 `cd /d "%~dp0"`，双击 exe 时 cwd 即 exe 目录。`使用说明.txt` 已写明；用户若把 exe 单独拷走或把快捷方式起始位置设错可能失败。
- **包内容核对**：`pyi-archive-viewer -l` 列出 146 项：含 `web\index.html`、`web\mascot\{mascot_bus,renderer_art,renderer_placeholder}.js`、`web\ui-v2\` 资产、deep-chat/lrc-file-parser 与 `web\vendor\THIRD_PARTY_NOTICES.md`、webview 的 WebView2 DLL 与 pythonnet/clr_loader；**无** `config.json`、`playlists.json`、`cover_cache`、`_private`、`aplayer`（grep 0 命中）。便携 zip 条目同样无禁止文件。

### 6.3 冻结态验证

| 检查 | 结果 |
|---|---|
| 源码态单测（改动后） | 161/161 OK（`unittest-final.log`） |
| 冻结 exe `--port 8899 --no-open`（cwd=dist）无头 Chrome | **25/25**（`frozen-check.json`，`shots/frozen-01..07`）：renderer art、侧栏 236、壁纸显示、单 canvas、0 本地缺失、壁纸改 45%/tinted 刷新后持久化、AI 抽屉打开（无 assistant 配置状态）且 art 立绘/徽章加载、本地曲库 5 行且 `#playerAudio` 播放中、真实搜索 12 行、任务抽屉；**0 console error / 0 失败请求 / 0 ≥400**；搜索前**零外部请求**，搜索后仅 4 张酷我封面内容图（`img1.kuwo.cn`，原有内容行为，不是 CDN 资产） |
| 冻结 exe `--desktop --port 8898` 真实 WebView2 窗口（CDP 9335） | **9/9**（`frozen-webview2-report.json`，`shots/frozen-wv2-01..03`）：UA `Edg/159.0.0.0` + WebView2 159、1184×781、renderer art、侧栏 236、壁纸、单 canvas、无溢出、0 本地缺失、AI 抽屉（stage 图加载）、曲库；0 console error |
| 默认双击路径 | 用 `启动.bat`（staging 副本、无参数）→ 进程启动，CDP 9336 出现 `Infinity Music Downloader · 无限音乐下载器` 页面（http://127.0.0.1:8765/）→ 默认 `--desktop` 生效。之后该实例与 8800 的实验实例均已关闭 |
| 便携 zip 解压实测 | 解压后 exe sha256 与 `dist/…exe` 一致；在解压目录 `--port 8896 --no-open` 复跑同一套检查 **25/25**（`zip-check.json`，`shots/zip-01..07`）；解压目录测试后已清理 |
| 冻结路径 | `%APPDATA%` 在本机被安全软件拦截 → `DATA_DIR` 自动回退到 exe 目录（`dist/logs/server.log` 实际生成，证明回退路径可用）；正常机器应走 `%APPDATA%/InfinityMusicDownloader`（未在本机验证成功创建） |
| 断网 | 未物理断网：以“全本地资产（ui-v2.css 65 url 0 缺失、index 外链 0）+ 搜索前 CDP 网络记录零外部请求”佐证离线启动；在线搜索在联网下验证（仅内容封面直连 kuwo） |

### 6.4 已知边界

- 本机 `%APPDATA%` 写入被拦，打包运行数据的 APPDATA 正常路径在本机未能成功验证（只验证了回退路径）。
- 未在另一台干净 Windows 机器上试跑；未做代码签名（SmartScreen 可能提示）。
- 未做正式安装器（exe 为便携单文件 + zip；`install.py` 的 Python 安装方式保持不变）。
- 390px 窄版仍只在无头 Chrome 验证；冻结 exe 未测 2× DPR 与折射帧率。
