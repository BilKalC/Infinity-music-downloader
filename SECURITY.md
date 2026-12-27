# 安全策略（Security Policy）

## 支持的版本

| 版本 | 是否接收安全修复 |
|---|---|
| 1.0.x（当前正式版） | ✅ |
| 1.0.0-beta.* / 早期内部迭代 | ❌ |

## 报告漏洞

- 请**不要**在公开 Issue 中贴出 API Key、`config.json`、`playlists.json`、本机路径截图或完整日志。
- 请通过 GitHub 仓库的 **Security → Report a vulnerability**（Private vulnerability reporting）私下提交；若该入口不可用，请在 Issue 中只写「需要私下联系」并留下复现步骤概要（不含敏感信息），维护者会另行联系。
- 请尽量包含：受影响的版本号（`/api/ping` 的 `version`）、操作系统与 WebView2 版本、复现步骤、预期/实际行为。

## 本项目的安全边界

- 服务只监听 `127.0.0.1`，定位为**本机个人工具**；不要把端口或 `/api/*` 暴露到公网（默认无鉴权，本机任何进程/用户都可访问）。
- AI 助手的 API Key 只保存于本机 `config.json`（源码版 `desktop/config.json`，冻结版 `%APPDATA%\InfinityMusicDownloader\config.json`），不会返回给前端或写入日志；请勿把它提交进 Git 或贴到 Issue。
- 仓库的 `.gitignore` 已排除 `_private/`、`design/`、`task-progress/`、`config.json`、`playlists.json`、`cover_cache/`、`logs/`、`dist/`、`installer/{build,dist,payload}/` 等本地资产。提交前请运行 `git status` 自查，不要强制 `git add -f` 添加被忽略的文件。
- 本项目通过第三方公开网络接口提供搜索/歌词/试听/下载能力，上游接口可能变更或失效；不提供账号体系或付费内容绕过。详见 [DISCLAIMER.md](DISCLAIMER.md)。
- 本项目**未做代码签名**：从 Release 下载的 exe 首次运行可能触发 SmartScreen 或安全软件提示；请从本仓库的 Release 页面下载，并对照 `SHA256SUMS.txt` 校验。
- 第三方开源组件及其许可：见 [desktop/web/vendor/THIRD_PARTY_NOTICES.md](desktop/web/vendor/THIRD_PARTY_NOTICES.md)。
