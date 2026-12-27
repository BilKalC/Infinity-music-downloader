# 发布说明 · UI v2 与看板娘定稿落地

- **版本**：`1.0.0-beta.2`（**不升级**；rc.N / 1.0.0 待用户拍板）
- **日期**：2026-12-27
- **性质**：本地交付（源码 + 安装目录 + Windows 便携打包产物）；**未 git commit / tag / push / GitHub Release**（仓库仍无 commit、无 remote）
- **验收记录**：[验收记录-UI-v2与看板娘落地.md](验收记录-UI-v2与看板娘落地.md) · **看板**：`ui-delivery-release`

## 主要变化

- **UI v2 落地**（设计 ⑥ v2 已验收成果接入 `desktop/web/`）：
  - 玻璃外壳：236px 悬浮侧栏（宽 ≥900）/ 窄版顶栏胶囊 + 滑入菜单（<900）；标题 36 / 34px；圆角 28 / 16 / 14；`data-theme=dark data-glass=standard data-flow=on`。
  - 壁纸与外观：`window` / `rooftop` 双壁纸（16:9 + 9:16）、压暗 0–60%、模糊 0–12px、玻璃三档（清透/标准/浓色）、跟随封面取色、流动光斑开关；**壁纸抽屉**即时应用并持久化到 `localStorage['imd.ui.v2']`；壁纸只在搜索·单曲视图显示。
  - 全部业务界面 v2 化：搜索三模式、专辑详情、任务、本地曲库、播放列表、设置、AI 抽屉、迷你栏/大播放面板/队列/歌词。
  - 新组件：左侧状态卡（idle/download/done/fail 徽章）、`ico-mask` 42 图标族、空态插画、AI 抽屉看板娘脸图 banner + `face-cap`、播放器 `.pp-ambient` 看板娘氛围位。
  - **看板娘定稿渲染器 `mascot/renderer_art.js`（id `'art'`）**：`ui-v2/assets/mascot_stage.png` + 4 态徽章（72/108/216 px），cue 动画；图片失败回落到 placeholder 渲染器。`mascot_bus.js` / `renderer_placeholder.js` API 与 9 cue 语义未变；stage 子树无 canvas（契约 v1.3 §13 唯一例外：背景 `<canvas class="fluid">`）。
  - 后端：`server.py` 新增只读 `/ui-v2/<rel>`（MIME 白名单 + 防穿越）；`playlists.py` / `covers.py` 数据路径改读 `server.DATA_DIR`（开发态=桌面目录；冻结态见下）。
- **冻结态（打包）支持**：`desktop.spec`（PyInstaller 6.22.3 onefile）；`sys._MEIPASS/web` 读资源；`%APPDATA%\InfinityMusicDownloader` 存 config/logs/playlists/cover_cache（写失败回退 exe 目录）；冻结 exe 无参数默认 `--desktop`；`desktop/InfinityMusicDownloader.exe.config`（`loadFromRemoteSources`）让 pywebview/pythonnet 在冻结态正常加载；`runtime_tmpdir="."` + `启动.bat` 兼容本机火绒对系统 TEMP 的拦截。
- **安装目录**：`F:\Apps\InfinityMusicDownloader` 已同步（`web/ui-v2/`、`renderer_art.js`、更新后的 `server.py/install.py` 等；`config.json` sha256 未变，assistant 配置保留）。8766 服务在 0 任务时重启后加载了新 server.py。

## 打包产物（`dist/`）

| 文件 | 大小（字节） | SHA-256 |
|---|---|---|
| `InfinityMusicDownloader.exe` | 18,545,903 | `20c5f3ab02ed4296ced0ea2c8d7c42035f557022dc5efdaf1e8d02b3d9a042d2` |
| `InfinityMusicDownloader-portable.zip` | 18,324,368 | `45a16b7c38d992a1edcb73023c14f7bc874b47295f366734a246e07fb0645b4c` |
| `InfinityMusicDownloader.exe.config` | 431 | 随 exe 放在同目录（必需） |
| `SHA256SUMS.txt` | — | 上面两行 `sha256sum` 格式 |

便携 zip 内目录 `InfinityMusicDownloader-portable/`：`InfinityMusicDownloader.exe`、`InfinityMusicDownloader.exe.config`、`启动.bat`、`使用说明.txt`、`THIRD_PARTY_NOTICES.md`。

**用法**：解压整个 zip 到可写位置 → 双击 `启动.bat`（推荐；先切到 exe 所在目录再启动）或直接双击 exe → 独立 WebView2 窗口。
**包内不含**：`config.json`、`playlists.json`、`cover_cache/`、`_private/`、任何用户数据。
**运行数据**：优先 `%APPDATA%\InfinityMusicDownloader`；若写入被安全软件拦截，自动回退 exe 同目录（本机实测回退到 `dist/`，日志已见）。`logs/` 与 `_MEI*` 为运行期产生，可删。
**注意**：本机若装有火绒等 HIPS，单文件 exe 需要以“当前工作目录 = exe 所在目录”的方式启动（`启动.bat` 已处理；快捷方式的“起始位置”要设为 exe 目录）。未做代码签名，SmartScreen 可能提示。

## 验证摘要

| 项 | 结果 |
|---|---|
| 单元测试 `python -m unittest discover -s tests` | **161 / 161 OK** |
| 源码态无头 Chrome（真实后端，1184×781 + 390×844） | **32 / 32**，0 console error / 0 失败请求 / 0 本地资产缺失 |
| 源码态真实 WebView2 独立窗口（pywebview，1184×781） | **22 / 22**，外观持久化 + 本地播放 + 大面板 + 真实搜索 |
| 安装目录副本（临时 8792，无头 Chrome） | **12 / 12** |
| 冻结 exe `--port 8899 --no-open`（无头 Chrome） | **25 / 25**（`frozen-check.json`） |
| 便携 zip 解压后同套检查（`--port 8896`） | **25 / 25**（`zip-check.json`） |
| 冻结 exe `--desktop` 真实 WebView2 窗口 | **9 / 9**（`frozen-webview2-report.json`） |
| `启动.bat` 默认双击路径 | 进程启动并出现窗口页面（CDP 9336，`http://127.0.0.1:8765/`） |
| 归档检查 | 146 项：含 `web/index.html`、`web/ui-v2/**`、`web/mascot/**`、`web/vendor/**`、webview/pythonnet；**无** config.json / playlists.json / _private / cover_cache / aplayer |

截图：`task-progress/ui-delivery-release/shots/` —— 源码态 `01–28`、WebView2 `wv2-01..08`、安装副本 `installed-01..02`、冻结 exe `frozen-01..07` 与冻结窗口 `frozen-wv2-01..03`、zip 解压后 `zip-01..07`。

## 未做 / 已知边界

- **未 git commit / tag / push / GitHub Release**：仓库尚无 commit、无 remote；发布方式请用户拍板。
- **版本未升级**（仍 `1.0.0-beta.2`）：是否升 `1.0.0-rc.N` / `1.0.0` 由用户后续拍板，所有位置版本号一致。
- 未做代码签名与正式安装器（exe 为便携单文件 + zip；Python 安装方式 `install.py` 保持）。
- 未物理断网测试：以零外链（index 外部 src/href 0、ui-v2.css 65 个 url 全本地）+ CDP 记录“搜索前零外部请求”佐证；搜索后仅有 4 张 kuwo 封面内容图（原有内容行为，不是运行时 CDN 资产）。
- 390px 窄版只在无头 Chrome 验证（WebView2 窗口最小 900）；未测 2× DPR 壁纸与折射帧率。
- 本机 `%APPDATA%` 写入被安全软件拦截 → 只实际验证了回退路径（exe 目录）；正常机器应走 APPDATA，未在本机成功验证 APPDATA 创建。
- 未在另一台干净 Windows 机器上试跑。
- 未在冻结 exe 中发送 AI 对话或创建下载任务（AI 面板未配置态打开正常；在线搜索 + 本地播放 + 外观已测）。后端接口由 161 个单测覆盖。
