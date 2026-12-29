<div align="center">
  <img src="docs/github/hero.png" alt="Infinity Music Downloader — 无限音乐下载器 1.0.0 正式版" width="100%">
</div>

<h1 align="center">Infinity Music Downloader · 无限音乐下载器</h1>

<p align="center">
  <strong>搜歌、专辑、一句歌词 —— 想听就下载。</strong><br>
  一款本地优先的 Windows 桌面音乐工具：搜索、无损下载、播放、歌单与 AI 助手，一个应用全部装下。
</p>

<p align="center">
  <a href="https://github.com/BilKalC/Infinity-music-downloader/releases/tag/v1.0.0"><img alt="GitHub Release" src="https://img.shields.io/github/v/release/BilKalC/Infinity-music-downloader?style=flat-square&label=release"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/BilKalC/Infinity-music-downloader?style=flat-square&label=license"></a>
  <a href="https://github.com/BilKalC/Infinity-music-downloader/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/BilKalC/Infinity-music-downloader/actions/workflows/tests.yml/badge.svg?branch=main"></a>
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-0078D6?style=flat-square&logo=windows11&logoColor=white">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="MCP: 18 tools" src="https://img.shields.io/badge/MCP-18%20tools-E5BC6E?style=flat-square">
</p>

<p align="center">
  <a href="#下载安装"><strong>下载安装</strong></a> ·
  <a href="#界面预览">界面预览</a> ·
  <a href="#功能一览">功能一览</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#给-ai-agent-的入口">Agent 入口</a> ·
  <a href="#文档导航">文档</a>
</p>

## 界面预览

| **单曲搜索** — 行内试听，音质任选 | **专辑详情** — 整张或挑曲，一键下载 |
| :---: | :---: |
| <img src="docs/github/screenshots/search.png" alt="单曲搜索与行内试听" width="100%"> | <img src="docs/github/screenshots/album.png" alt="专辑详情与批量下载" width="100%"> |
| **按歌词搜歌** — 记得一句词就够 | **播放器** — 本地与在线，逐行歌词同步 |
| <img src="docs/github/screenshots/lyric.png" alt="按歌词搜歌" width="100%"> | <img src="docs/github/screenshots/player.png" alt="播放器与逐行歌词" width="100%"> |
| **播放列表** — 已下载与待下载混合歌单 | **AI 助手** — 聊天里搜歌、下单、管歌单 |
| <img src="docs/github/screenshots/playlists.png" alt="播放列表" width="100%"> | <img src="docs/github/screenshots/assistant.png" alt="AI 助手" width="100%"> |

> 截图来自 1.0.0 桌面版界面；曲库内容为演示数据。

## 功能一览

| 能力 | 能做什么 |
| :--- | :--- |
| **搜歌 · 专辑 · 歌词** | 三种入口找歌：单曲搜索、专辑搜索、一行歌词反查歌名；结果行内直接在线试听。 |
| **下载** | 单曲、多选、整张专辑或整张播放列表一键下单；FLAC 无损优先，自动降级到 MP3 320K / 128K；同时保存 `.lrc` 歌词。 |
| **播放** | 本地曲库 + 在线试听；原生 `<audio>` 播放器、底部迷你栏与展开大面板；逐行歌词高亮、点击跳转、进度拖动。 |
| **播放列表** | 命名歌单同时管理本地已下载曲目与待下载在线曲目，四态（已下载 / 下载中 / 待下载 / 文件已移除）实时可见；整列表下载不设 20 首上限；永不删除本地音频文件。 |
| **AI 助手** | 应用内对话抽屉，用自然语言搜歌、下单下载、查进度、管理播放列表；自备任意 OpenAI 兼容 API，密钥只存本机，删除/清空/批量下载等敏感操作先确认。 |
| **多 Agent 入口** | MCP（18 个工具）、CLI（全部子命令 `--json`）、本地 HTTP API 共享同一个任务队列与曲库，所有入口状态互通。 |
| **Windows 桌面** | 原生 WebView2 窗口，一键安装器 / 便携版 / 单文件 exe 任选；无桌面依赖时自动回退默认浏览器。 |

## 下载安装

### 一键安装（推荐）

1. 打开 **[Releases · v1.0.0](https://github.com/BilKalC/Infinity-music-downloader/releases/tag/v1.0.0)**，下载 `InfinityMusicDownloader-Setup-1.0.0.exe`。
2. 双击运行并按提示安装；升级时保留已有配置与歌单。
3. 安装完成后从桌面或开始菜单打开 **Infinity Music Downloader**。

> 静默安装（可选）：
> ```powershell
> .\InfinityMusicDownloader-Setup-1.0.0.exe --silent --target "D:\Apps\InfinityMusicDownloader" --no-shortcut --no-launch
> ```

### 其他下载方式

| 文件 | 适合谁 |
| :--- | :--- |
| `InfinityMusicDownloader-Setup-1.0.0.exe` | **推荐**。一键安装、创建快捷方式、支持升级。 |
| `InfinityMusicDownloader-portable.zip` | 便携使用：完整解压后双击 `启动.bat`（请勿单独拷贝 exe）。 |
| `InfinityMusicDownloader.exe` | 单文件主程序，免安装直接运行。 |
| `SHA256SUMS.txt` | 校验下载文件完整性。 |

- 系统要求：**Windows 10 / 11（64 位）**。界面需要较新的 Microsoft Edge WebView2 Runtime（Windows 11 通常已内置；缺失时自动改用默认浏览器打开界面）。
- 下载内容与配置只保存在本机；冻结版运行数据位于 `%APPDATA%\InfinityMusicDownloader`。
- 当前安装包未签名，SmartScreen 可能出现提示，请先核对 SHA-256 再运行：

```powershell
Get-FileHash .\InfinityMusicDownloader-Setup-1.0.0.exe -Algorithm SHA256
```

## 快速开始

### 界面

启动后即可在左侧切换 **搜索 / 任务 / 曲库 / 播放列表 / AI 助手**：搜索框输入歌名、专辑名或一句歌词，选好音质点下载；底部迷你栏随时控制播放。下载目录、外观与 AI 助手 API 在「设置」里调整。

### 命令行（推荐给 Agent）

```powershell
python imd.py ping --json                      # 检查本地服务（未启动会自动拉起）
python imd.py song-search "晴天" --json         # 单曲搜索
python imd.py lyric-search "故事的小黄花" --json # 按歌词搜歌
python imd.py album-search "叶惠美" --json      # 专辑搜索
python imd.py album 1293 --json                # 查看专辑曲目
python imd.py album-download 1293 --quality auto --wait --json
python imd.py song-download 228908 --quality auto --wait --json
python imd.py jobs --json                      # 查看全部任务（跨 Agent 共享）
```

- 加 `--wait` 阻塞到下载完成；去掉则立即返回 `job_id`，用 `python imd.py job <job_id> --json` 轮询。
- 完整子命令（含 `playlist-*` 播放列表系列）见 `python imd.py --help`，或 `python imd.py guide --json` 获取机器可读的能力说明。

### 从源码运行

```powershell
git clone https://github.com/BilKalC/Infinity-music-downloader.git
cd Infinity-music-downloader
python desktop/server.py --desktop      # 原生窗口（需 pip install pywebview）
python desktop/server.py --open         # 用默认浏览器打开界面
```

- Python 3.10+。核心服务只依赖 Python 标准库；`pywebview`（+ WebView2）仅用于原生桌面窗口，可选，加载失败会自动回退浏览器。
- 运行测试：

```powershell
python -m unittest discover -s tests
```

## 给 AI Agent 的入口

| 入口 | 用法 |
| :--- | :--- |
| **MCP**（stdio，18 个工具） | 把 `desktop/mcp_server.py` 配置到 MCP 客户端；WorkBuddy / dsh / Codex 的配置模板在 `agents/`，工具参数与返回字段见 [desktop/AGENT.md](desktop/AGENT.md)。 |
| **命令行 CLI** | `python imd.py`，全部子命令支持 `--json`；旧版 `desktop/kwdl.py` 命令保持兼容。 |
| **本地 HTTP API** | 默认 `http://127.0.0.1:8765`（端口被占用时自动顺延，实际地址以 `python imd.py ping --json` 为准）；端点清单与示例见 [agents/HTTP_API.md](agents/HTTP_API.md)。 |
| **能力自描述** | `GET /api/agent/guide` 或 `python imd.py guide --json`。 |

所有入口共用同一个本地服务、任务队列与曲库——网页上提交的下载任务，Agent 在 `jobs` 里同样能看到并取消，反之亦然。服务只监听 `127.0.0.1`；AI 助手 API Key 仅保存于本机配置。

## 文档导航

| 文档 | 内容 |
| :--- | :--- |
| [docs/发布说明-1.0.0.md](docs/发布说明-1.0.0.md) | 1.0.0 正式版功能、修复与升级说明 |
| [docs/最终打包计划.md](docs/最终打包计划.md) | 安装器与打包产物的组成及复现方式 |
| [docs/产品重定位接口契约.md](docs/产品重定位接口契约.md) | 搜索、下载与任务接口契约 |
| [docs/播放器升级接口契约-v1.3.md](docs/播放器升级接口契约-v1.3.md) | 本地曲库、播放器与在线试听契约 |
| [docs/设计落地对照表.md](docs/设计落地对照表.md) | UI v2 设计与实现的对照 |
| [agents/SETUP.md](agents/SETUP.md) · [agents/HTTP_API.md](agents/HTTP_API.md) | MCP 客户端接入 · HTTP API 参考 |
| [AGENTS.md](AGENTS.md) · [desktop/AGENT.md](desktop/AGENT.md) | Agent 操作手册 · MCP 工具明细 |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) | 参与贡献 · 安全说明 |

## 架构一览

```text
desktop/web/            前端单页（HTML/CSS/JS，UI v2，离线 vendor）
desktop/server.py       本地 HTTP 服务 · 任务引擎 · AI 助手代理
desktop/kuwo.py         搜索与下载解析协议
desktop/playlists.py    播放列表数据层        desktop/covers.py  封面解析与缓存
desktop/mcp_server.py   MCP 服务              desktop/kwdl.py    CLI 实现（imd.py 转发）
installer/              一键安装器             tests/             自动化测试
android/                实验性 Android 原型（未随桌面版发布）
```

## 参与贡献

欢迎 Issue 与 Pull Request。提交前请先跑一遍 `python -m unittest discover -s tests`，并阅读 [CONTRIBUTING.md](CONTRIBUTING.md)；安全问题请按 [SECURITY.md](SECURITY.md) 私下反馈。

## 许可与声明

- 本项目以 **MIT** 协议开源，详见 [LICENSE](LICENSE)。
- 本项目与任何音乐平台均无关联，仅供个人学习与本地音乐管理使用；下载与使用内容请遵守当地法律法规及平台条款，支持正版音乐。使用前请阅读 [DISCLAIMER.md](DISCLAIMER.md)。

<div align="center">
  <sub>如果这个项目合你心意，欢迎点一颗 ⭐ Star</sub>
</div>
