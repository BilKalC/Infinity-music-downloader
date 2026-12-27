# deep-chat (vendored)

本目录是开源聊天 Web Component **deep-chat** 的本地原样副本，用于软件内「AI 助手」对话框的聊天界面（气泡、输入框、发送/停止、流式文本、加载气泡、自动滚动）。运行时不访问任何 CDN，离线可用。

- **上游仓库**：https://github.com/OvidijusParsiunas/deep-chat
- **npm 包**：`deep-chat`
- **版本**：v2.5.1
- **许可证**：MIT License（Copyright (c) 2024 Ovidijus Parsiunas），全文见同目录 `LICENSE`
- **取用文件**：`dist/deepChat.bundle.js`（单文件 ESM，自注册 `<deep-chat>` 自定义元素，无外部 import）
- **实际来源**：`https://registry.npmmirror.com/deep-chat/-/deep-chat-2.5.1.tgz`（npmmirror 国内镜像；tarball sha256 `edb66799399ecd61662b48446d6b29867976ddbe1b72a0e57fbec235b861d761`）。上游等价地址：`https://cdn.jsdelivr.net/npm/deep-chat@2.5.1/dist/deepChat.bundle.js` / `https://unpkg.com/deep-chat@2.5.1/dist/deepChat.bundle.js` / `https://registry.npmjs.org/deep-chat/-/deep-chat-2.5.1.tgz`。

## 文件与校验

| 文件 | 大小（字节） | SHA-256 | 说明 |
|---|---:|---|---|
| `deepChat.bundle.js` | 386,971 | `6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84` | 上游 `dist/deepChat.bundle.js` 原样副本，未修改 |
| `LICENSE` | 1,075 | `12d11204300c461fc3ba872703c1f15e8dc8e07fb58a3111d476ae6903db5388` | MIT 许可证全文，随分发保留 |
| `llms.txt` | 10,905 | — | 上游 `main` 分支的离线配置参考（文档用，不随安装包分发） |

哈希与上游 npm 2.5.1 包一致（`npm pack deep-chat@2.5.1` 后 `dist/deepChat.bundle.js` 的 sha256 同上）。

## 内置依赖（均已打入单文件 bundle）

| 依赖 | 许可证 | 用途 |
|---|---|---|
| `remarkable` | MIT（Jon Schlinkert） | Markdown 渲染（本项目在 `remarkable` 配置中关闭 HTML，按纯文本安全渲染） |
| `speech-to-element` | MIT（Ovidijus Parsiunas） | 语音输入/朗读能力（本项目全部禁用，不启用任何语音功能） |
| `@microsoft/fetch-event-source` | MIT（Microsoft） | SSE 客户端（仅 deep-chat 直连模型服务时使用；本项目未启用直连，仅走自定义 `connect.handler`） |

## 本项目如何使用

- `desktop/web/index.html` 以 `<script type="module" src="vendor/deep-chat/deepChat.bundle.js"></script>` 本地相对路径加载，不访问 CDN。
- 通过 `connect = { stream: true, handler }` 自定义流式适配器消费后端 `POST /api/assistant/chat` 的 SSE；**不启用** `directConnection` / `webModel` / `demo`，API Key 只保存在后端 `config.json`。
- 附件、图片、GIF、相机、麦克风、语音输入/朗读、拖放均禁用；`remarkable` 关闭 HTML。
- 升级 vendor 的方式：从 npm（或国内镜像 `registry.npmmirror.com`）下载目标版本 tarball，解包后把 `package/dist/deepChat.bundle.js` 覆盖到本目录并更新本 README 的版本/大小/哈希，同时更新 `desktop/web/vendor/THIRD_PARTY_NOTICES.md`；运行 `tests/test_mascot_contract.py` 校验哈希。
