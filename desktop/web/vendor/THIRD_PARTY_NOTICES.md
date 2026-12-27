# Third-Party Notices

本目录下的第三方前端库均随应用本地分发（vendored），运行时不访问任何 CDN。当前网页使用以下三个第三方前端库（另有自研零依赖的看板娘脚本 `desktop/web/mascot/*.js` 与 UI v2 资产 `desktop/web/ui-v2/`，不属于第三方）：

## lrc-file-parser

- **项目**：lrc-file-parser
- **版本**：v2.5.0
- **许可证**：MIT License
- **原始仓库**：https://github.com/lyswhut/lrc-file-parser
- **版权归属**：Copyright (c) 2018 lyswhut
- **用途**：原生 `<audio>` 自绘播放器的 LRC 歌词解析与逐行同步（解析本地同名 `.lrc` 与在线 `/api/lyric?rid=` 返回的 LRC 文本，按播放进度逐行高亮，并支持点击歌词行跳转）。音频播放内核为浏览器原生 `<audio>`，不依赖其他第三方播放库。
- **本地文件**（均位于 `desktop/web/vendor/` 下）：

| 文件 | 大小（字节） | SHA-256 | 说明 |
|---|---:|---|---|
| `lrc-file-parser/lrc-file-parser.min.js` | 9,424 | `03028D6ECFA16E7DCD0FAA21B7C24FEC9E1730A90241354751BA4DAAFCD1845E` | 上游 `dist/lrc-file-parser.min.js` 原样副本，保留头部许可注释，未修改 |
| `lrc-file-parser/LICENSE` | 1,064 | `99FEAA133D4339C951C559C16B657C47D8AFE7F84C3C53C89146530D7AC8A096` | MIT 许可证全文，随分发保留 |

- **许可证全文**：见 [lrc-file-parser/LICENSE](lrc-file-parser/LICENSE)。

## deep-chat

- **项目**：deep-chat
- **版本**：v2.5.1
- **许可证**：MIT License
- **原始仓库**：https://github.com/OvidijusParsiunas/deep-chat
- **版权归属**：Copyright (c) 2024 Ovidijus Parsiunas
- **用途**：软件内「AI 助手」对话框的聊天界面 Web Component（消息气泡、输入框、发送/停止按钮、流式文本渲染、加载气泡、自动滚动、Markdown）。本项目通过自定义 `connect.handler` 适配器消费后端 `/api/assistant/chat` 的 SSE，不启用直连模型、语音、图片、附件等功能；运行时不访问 CDN。
- **本地文件**（均位于 `desktop/web/vendor/deep-chat/` 下）：

| 文件 | 大小（字节） | SHA-256 | 说明 |
|---|---:|---|---|
| `deep-chat/deepChat.bundle.js` | 386,971 | `6844EAF354E19D50DCDD8EE78968D6AE32CCD4B9F15A883902D60E93D69CAF84` | 上游 `dist/deepChat.bundle.js` 原样副本（单文件 ESM），未修改 |
| `deep-chat/LICENSE` | 1,075 | `12D11204300C461FC3BA872703C1F15E8DC8E07FB58A3111D476AE6903DB5388` | MIT 许可证全文，随分发保留 |

- **许可证全文**：见 [deep-chat/LICENSE](deep-chat/LICENSE)。
- **内置依赖**（已打入上述单文件 bundle，均为 MIT）：

| 依赖 | 许可证 | 版权归属 |
|---|---|---|
| `remarkable` | MIT | Copyright (c) 2014-2016 Jon Schlinkert |
| `speech-to-element` | MIT | Copyright (c) Ovidijus Parsiunas |
| `@microsoft/fetch-event-source` | MIT | Copyright (c) Microsoft Corporation |

## liquid-glass-skill（UI v2 玻璃材质）

- **项目**：liquid-glass-skill
- **作者 / 版权归属**：Copyright (c) 2026 Xenit (Mehmet)
- **许可证**：MIT License（原文见 `desktop/web/ui-v2/vendor/liquid-glass/LICENSE`）
- **原始仓库**：https://github.com/xenitV1/liquid-glass-skill
- **用途**：UI v2 的 Liquid Glass 玻璃材质基元（`.glass` 基元、边缘高光、折射脚本）。本项目将其本地化到 `desktop/web/ui-v2/vendor/liquid-glass/` 并叠加本项目色板（`ui-v2/glass.css`），运行时不访问 CDN。
- **本地文件**（位于 `desktop/web/ui-v2/vendor/liquid-glass/` 下，均为上游原样副本，未修改）：

| 文件 | 大小（字节） | SHA-256 | 说明 |
|---|---:|---|---|
| `tokens.css` | 20,377 | `3D73B1949EE0B20E56A250FF96EF46F9DAC282FBEA082CE65FD6D8ADA00BCA64` | 玻璃变量与 `.glass` 基元、折射相关样式 |
| `refraction.js` | 17,032 | `71891328A96B29C80AD61AD209C68AC100119BF4372B93C45E5E9FE0C004E949` | 静止模式真实轮廓折射脚本（流动模式由 `fluid.js` 加 `.norefract` 关闭） |
| `LICENSE` | 1,092 | `1DB6E9F29AFA6AEE4BB4699834618EC8EEA13DEE44BA026C44EC25377C4771C1` | MIT 许可证全文，随分发保留 |
