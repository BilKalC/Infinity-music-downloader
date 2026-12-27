# 免责声明与使用边界

本声明适用于 **Infinity Music Downloader（无限音乐下载器）** 及其五类能力：音乐搜索与下载、专辑搜索与下载、按歌词搜歌名、下载管理与配置、播放与试听（本地播放 + 在线试听），以及 v1.4.0 新增的界面能力 **AI 助手对话框**。

1. 本项目为个人学习与技术研究产物，仅用于理解音乐搜索、歌词检索、直链解析、下载管理与流式播放的实现原理；不得用于商业用途或侵犯他人合法权益。
2. 本项目**不包含、不分发、不引用**任何第三方应用的 APK、安装包、反编译代码、资源文件、图标或签名；相关逆向分析原始材料仅保存在本机 `_private/` 且已被 `.gitignore` 排除，不会进入公开仓库或 Release。
3. 音频、歌词、专辑封面等内容的著作权及相关权利归原权利人或版权方所有。请遵守所在地法律法规与服务条款，仅在合法授权范围内使用，不得用于商业用途或传播受版权保护的内容。
4. 本项目依赖的第三方公开接口可能因策略调整、签名变更或风控而失效，作者不保证其持续可用性，也不对由此产生的任何损失承担责任。
5. 如权利人提出异议，将停止分发并下架相关代码与发布物。
6. 本项目不提供账号体系或付费内容绕过。v1.3.0 起支持**本地播放与在线试听**：本地播放仅播放用户已下载到本机下载目录（`out_dir`）中的本地音频；在线试听由后端代理流式播放搜索结果对应的音频（默认 `mp3_128`，可选 `mp3_320`/`flac`），**不落盘、不缓存音频文件、不创建下载任务、不改任务队列、不向上游直链暴露给前端**。下载仍须用户显式发起（结果行下载、`POST /api/job` 或试听面板手动「下载此曲」）；试听不会自动下载，下载完成也不会自动加入播放队列。上述功能不改变音频与歌词内容的权利归属，也不代表获得任何内容的授权；任务/试听中的时长、音质、封面等信息仅用于辅助识别与选择。
7. **AI 助手使用用户自备的第三方 API**：AI 助手对话框（v1.4.0）不内置任何模型或 API Key，用户在设置中填写的 Base URL、API Key 与模型由用户自行提供并配置；**API Key 仅保存在本机 `desktop/config.json`，不上传本软件服务器、不回显到页面或日志**；对话内容会发送到用户配置的 API 服务商，相关费用、内容合规与隐私由用户自负。本项目不对第三方 API 服务的可用性、准确性或其处理用户数据的方式负责；AI 助手生成的回复与工具调用结果仅供参考，下载任务仍需用户明确发起。
8. **第三方开源组件**：前端歌词解析使用开源项目 **lrc-file-parser v2.5.0**（MIT License，原始仓库 `https://github.com/lyswhut/lrc-file-parser`），静态文件与许可文本随仓库置于 `desktop/web/vendor/lrc-file-parser/`（`lrc-file-parser.min.js`、`LICENSE`）；AI 助手聊天界面使用开源项目 **deep-chat v2.5.1**（MIT License，Copyright (c) 2024 Ovidijus Parsiunas，原始仓库 `https://github.com/OvidijusParsiunas/deep-chat`），静态文件与许可文本置于 `desktop/web/vendor/deep-chat/`（`deepChat.bundle.js`、`LICENSE`、`README.md`），其内置依赖 remarkable、speech-to-element、@microsoft/fetch-event-source（均 MIT）已打入单文件 bundle。来源、版本、许可与用途详见 [`desktop/web/vendor/THIRD_PARTY_NOTICES.md`](desktop/web/vendor/THIRD_PARTY_NOTICES.md)。**v1.2.0 曾使用 APlayer v1.10.1（MIT，`https://github.com/DIYgod/APlayer`）作为本地播放内核；v1.3.0 已移除 APlayer 与 `desktop/web/vendor/aplayer/`，不再随仓库或安装包分发**，其历史记录仅保留于 `docs/决策记录.md` 与 `docs/验收记录-v1.2.0.md`。上述开源组件均为独立库，不属于任何第三方音乐应用；本项目不因引入这些开源组件而包含、分发或引用任何第三方应用的 APK、反编译代码或资源文件（第 2 条边界不变）。
