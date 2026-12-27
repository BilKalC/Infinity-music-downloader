# 参与贡献（Contributing）

感谢你愿意改进 **Infinity Music Downloader（无限音乐下载器）**！这是一个 Windows 桌面 + 本地 HTTP 服务 + Agent 接口的个人工具项目，欢迎 Issue、文档修正、测试与小型 Pull Request。

## 开发环境

- Windows 10/11，Python 3.10+（本项目在 Python 3.12 上验证）。
- 核心服务/下载/播放接口只用 Python 标准库；独立窗口可选依赖 `pywebview`（需 WebView2 Runtime），打包用 `PyInstaller`。

```powershell
# 在仓库根目录
pip install pywebview pyinstaller
python -m unittest discover -s tests        # 全量单测（当前 182 项）
python desktop/server.py --desktop          # 打开桌面窗口（缺 WebView2 自动回退浏览器）
python desktop/server.py --open             # 或仅启动服务并打开浏览器
python imd.py ping --json                   # 检查服务（自动发现/拉起）
```

首次运行会在 `desktop/` 下生成 `config.json`、`playlists.json`、`logs/`、`cover_cache/` 等运行期数据，**它们已被 `.gitignore` 排除，不要提交**。

## 提交前自查

1. **不要提交私有/本机文件**：`_private/`、`design/`、`task-progress/`、`dist/`、`installer/build/`、`installer/dist/`、`installer/payload/`、`*.miora`、`desktop/config.json`、`desktop/playlists.json`、`desktop/cover_cache/`、`desktop/logs/` 等。提交前 `git status` 确认；不要用 `git add -f` 绕过 `.gitignore`。
2. **不要泄露密钥**：`config.json` 里的 `assistant.api_key`、AI 服务凭据、日志里的本机路径都不要出现在 Issue / PR / 截图里；测试请用假 key（如 `sk-test-…`）。
3. **保持测试通过**：`python -m unittest discover -s tests`；涉及接口/页面行为时，补相应断言（已有 `tests/test_*.py` 可参考）。
4. **同步文档**：改对外能力时更新 `README.md`、`desktop/README.md`、`agents/HTTP_API.md`、`desktop/AGENT.md` 与 `docs/项目总进度.md`。
5. **代码风格**：Python 标准库优先、中文注释/日志与现有风格一致；前端在 `desktop/web/index.html` 与 `desktop/web/ui-v2/`；不要引入运行时 CDN，第三方前端库必须 vendored 并保留许可文件与 `THIRD_PARTY_NOTICES.md`。
6. **法律与合规**：遵守 [DISCLAIMER.md](DISCLAIMER.md)；不要提交或分发任何第三方应用 APK、反编译产物、音频文件或受版权保护的内容。

## Issue / PR 指引

- **Bug**：写清版本（`/api/ping` 的 `version`）、Windows 版本、复现步骤、期望/实际结果；日志请先脱敏（不含 API Key、完整本机路径）。
- **功能建议**：说明使用场景与期望行为；播放列表/下载/AI 助手等能力请先看 `README.md` 与 `docs/` 现有契约。
- **PR**：保持改动聚焦、说明测试结果；涉及 UI 的请附脱敏截图（避免出现本机用户名/路径）。
- 安全相关问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要公开 Issue。

## 许可

提交贡献即表示你同意以仓库的 [MIT License](LICENSE) 发布你的贡献；第三方组件保留各自许可。
