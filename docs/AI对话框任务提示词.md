# AI 对话框（v1.4.0）增量任务提示词 · 全 Agent 通用

> 把以下内容整篇发给任意具备「读写文件 + 执行命令」能力的开发 Agent 执行（WorkBuddy、Codex、Claude Code、Cursor、PhanthyWork、dsh 或自研 Agent 均可；不绑定某个产品）。本任务是 `v1.3.0` → `v1.4.0` 的**增量升级**：在软件内加一个「AI 助手」对话框，用户填入自己的 OpenAI 兼容 API（Base URL / API Key / 模型），模型通过 function calling 调用软件自身能力（搜歌、搜专辑、搜歌词、下单曲/专辑下载、查任务），流式回显到界面。
> **聊天界面移植现成开源项目 `deep-chat`（MIT，单文件 Web Component，v2.5.1）**，不要自己从头画气泡/输入框/流式渲染；后端与适配器自己写薄的。
> **看板娘只做占位渲染器**（不引入 Live2D / Cubism / pixi / `<canvas>` / 第三方库），但契约里的 stage 槽、事件总线、`window.IMDMascot` 接口这一步要落地。

**Agent 能力要求**（不具备就在交付/验收记录里如实标注跳过项，不得伪造结果）：

- 必会：读写工作目录文件、执行 `python` 与 `git` 命令、跑 `python -m unittest`。
- 建议：能跑 `node`（`test_mascot_contract.py` 的 `resolveCue` 单测在无 node 时可 `skipTest`）；能启动本地服务并访问 `http://127.0.0.1:8765–8795`。
- 可选：无头浏览器 / WebView2 真实窗口验收（做不到就把对应验收项标「跳过 + 原因」，其余自动化照做）。
- 通用红线：不改 `design/mascot/**`、不碰 `_private/`、不打包 exe、不 `git commit/push`（除非用户另行要求）。

---

## 角色与工作目录

你是 `Infinity Music Downloader（无限音乐下载器）` 的开发 Agent（不限定产品：WorkBuddy、Codex、Claude Code、Cursor、PhanthyWork、dsh 或自研 Agent 均可承接本任务）。
工作目录：`F:/Infinity-music-downloader`。

开工前先读：

1. `AGENTS.md`（操作约定、版本同步位置、测试跑法）
2. `docs/决策记录.md` 第 14 条（对话框 × 看板娘契约的决策摘要）
3. **`docs/对话框与看板娘预留契约.md`（v1.1）** —— §2 事件/状态机、§3 SSE 协议、§4 版面、§5 JS 接口、§8 触发源、§9 文件落点、§10 验收；**事件名、字段名、cue 枚举、接口名一律不可改**；契约里「路径可后议」的部分本提示词已定死为 `/api/assistant/*`；契约里「占位期零第三方依赖」的约束只约束**看板娘占位**，聊天面板按本提示词 §三 引入 `deep-chat`
4. `desktop/server.py`（路由、`load_config` / `save_config`、`_post_job`、`/api/agent/guide`、搜索端点）
5. `desktop/web/index.html`（顶栏 `.top-actions`、现有 modal / toast / CSS 变量、脚本区）
6. `agents/HTTP_API.md`、`desktop/AGENT.md`、`desktop/README.md`

当前状态：`v1.3.0`（2026-12-25 基线；`tests/` 50 项自动化全绿；`design/mascot/**` 是看板娘板块另一位 Agent 的产出，**绝不要改**；`_private/` 禁止触碰和提交）。

---

## 一、目标与范围

**一句话**：顶栏新增「AI 助手」按钮 → 打开右侧对话抽屉（左 `stage` 角色槽 + 右聊天区，按契约 §4）；首次使用引导去设置区填 Base URL / API Key / 模型名；发消息后后端以 OpenAI 兼容的 `/chat/completions`（`stream:true` + `tools`）跑工具循环，把过程按契约 §3 以 SSE 推给前端；前端把一个 `connect.handler` 适配器接到 vendored 的 `<deep-chat>` 组件上（`delta` → 气泡流式文本；`tool_call`/`tool_result` → 自己画的一条工具活动条 + 事件总线）。

**本轮要做**：

- **vendor `deep-chat` v2.5.1**（MIT，`dist/deepChat.bundle.js` 单文件）到 `desktop/web/vendor/deep-chat/`，+ LICENSE + 来源/哈希记录 + `THIRD_PARTY_NOTICES.md` 条目
- 后端 `/api/assistant/*`（配置读写、配置脱敏、SSE 对话、重置会话、可选模型列表）＋ `/api/agent/guide` 登记
- 前端「AI 助手」面板：`<deep-chat>` 承担对话 UI（输入、发送/停止、气泡、流式文本、加载气泡、自动滚动）；自己只写 **handler 适配器**、工具活动条、设置表单、新对话、占位 stage 槽
- `mascot/mascot_bus.js`（`window.IMDMascot` + `resolveCue` 纯函数 + `__imdMascot` 快照）与 `mascot/renderer_placeholder.js`（按契约 §5/§9 自研，零依赖）
- 现有搜索 / 下载流程按契约 §8 补 `emit`（只追加，不改原逻辑）
- 版本号 `1.4.0` 同步 + 文档 + 测试 + `docs/验收记录-v1.4.0.md`
- 真实链路调试用本机 **Magpie（喜鹊）网关**（见 §六）

**本轮不做**：见 §七硬边界。

---

## 二、后端（`desktop/server.py`，仅 Python 标准库）

> 不要引入 `requests` / `openai` / `httpx` 等任何第三方依赖，用 `urllib.request`。不要新增进程或子服务。

### 2.1 配置

- `config.json` 新增顶层 `assistant` 对象，**保留** `out_dir` / `port` 及其他字段不动：

```json
{
  "out_dir": "E:\\Music\\InfinityMusicDownloader",
  "port": 8766,
  "assistant": {
    "base_url": "",
    "api_key": "",
    "model": "",
    "timeout_s": 90,
    "max_tool_rounds": 6
  }
}
```

- 读写走现有 `load_config()` / `save_config()`（以及服务内现有配置锁，若有）；`load_config` 对缺 `assistant` 的老配置要容错补默认值；保存 `assistant` 子项时不能丢 `out_dir` 等其他键。
- **默认必须为空**：不预填任何厂商地址、模型、密钥，不写死 Magpie / `3425` / `deepseek` 等字样（文档示例里可以写「例如本机网关」，代码与默认配置里不行）。
- `base_url` 规范：合法 http/https URL，去掉末尾 `/`；客户可能填 `http://127.0.0.1:3425/v1`、`https://api.example.com/v1`；非法 scheme（file:/javascript: 等）→ 400。请求时再拼 `/chat/completions`、`/models`（若用户已带 `/v1` 不要重复拼）。
- `api_key` 脱敏红线：**只存本机 `config.json`**；**永不**出现在任何 HTTP 响应体、SSE 事件、`/api/agent/guide`、日志、错误消息、`tool_call.args` 里；前端只能看到 `has_key: true/false`。测试与文档里只用假 key（如 `sk-test`）。

### 2.2 端点

沿用现有 `Handler` 风格（`_json` / `_err` / `_q` / `_read_body` 等，以实际代码为准）。

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/api/assistant/config` | — | `{ok:true, configured:boolean, base_url:string, model:string, has_key:boolean}`（**不含 api_key**；`configured = base_url && model && has_key`） |
| POST | `/api/assistant/config` | `{base_url?, api_key?, model?, clear_key?}` | 同 GET。**`api_key` 省略或为空串 → 保留原 key**；`clear_key:true` → 清空；非空 → 更新（strip）。其它字段省略 → 保留原值。校验失败 400 `{ok:false,error}`；成功 200 `{ok:true,...}` |
| POST | `/api/assistant/reset` | `{id}` | 清空该会话内存历史 `{ok:true}`（id 不存在也返回 ok） |
| POST | `/api/assistant/models` | `{}`（用已保存配置） | **P1 可选（建议做，设置页很好用）**：`GET {base_url}/models`（Bearer key），只透传白名单字段 `{id, owned_by?, tool_call?}`，返回 `{ok:true, models:[...]}`；失败 502 `{ok:false,error}`（脱敏）；不返回 key、不改配置 |
| POST | `/api/assistant/chat` | `{id:"<会话id>", message:"<用户输入>"}` | `text/event-stream`（见 2.3） |

`/api/assistant/chat` 的前置校验（失败走普通 JSON，不是 SSE）：

- 未配置 → **400** `{ok:false, code:"NOT_CONFIGURED", error:"请先在设置中填写 API 地址、API Key 与模型"}`
- `message` 为空或去空白后 > 4000 字 → **400** `{ok:false, error:"..."}`；body 过大（如 > 64KB）→ 400/413
- `id` 缺失或非法（只允许 `[A-Za-z0-9_-]{1,64}`）→ 400
- 同 `id` 并发第二条请求 → 409 `{ok:false, code:"BUSY", error:"上一条还在回复中"}`

`GET /api/config` 与 `POST /api/config` **保持原语义不动**（不增不减字段，不回传 assistant 配置）。

### 2.3 SSE 协议（严格照契约 §3）

响应头：`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache`、`X-Accel-Buffering: no`、`Connection: close`。
注意：服务是 `HTTP/1.1`（`protocol_version = "HTTP/1.1"`），**不能**用 `_json` 那套 `Content-Length`。要么写 `Connection: close` + `self.close_connection = True` 流式写完关连接，要么自己编码 `Transfer-Encoding: chunked`；两者选其一，关键是**每帧写完立刻 `wfile.flush()`**，不能攒到整回合结束再发。前端适配器用 `fetch` + `res.body.getReader()` 读（**不是** `EventSource`，因为要 POST + 自定义 body）。

每帧格式：`data: <JSON>\n\n`；JSON 顶层固定 `"type"` + `"seq"`（流内从 1 递增）。

| type | 字段 | 发出时机 |
|---|---|---|
| `delta` | `text` | 助手正文增量（**已剥离情绪标签**）。首帧 `delta` 即「开口」 |
| `tool_call` | `id`, `name`, `args`(object) | 开始执行一次工具（**等上游把该 tool_call 的 name/arguments 收全后再发一条**，不要逐 chunk 发半截参数）；`args` 已脱敏（不含 key、不含本机绝对路径） |
| `tool_result` | `id`, `name`, `ok`, `summary?`, `error?`, `count?` | 工具返回；`summary` ≤ 60 字、`error` ≤ 120 字；**不下发完整结果集** |
| `emotion` | `cue`, `intensity?` | 可选；`cue` ∈ 9 个枚举，越界丢弃；只来自模型显式标注或后端规则 |
| `done` | `finish` ∈ `ok`\|`stopped`\|`error`, `usage?` | 回合结束，**必关流** |
| `error` | `code`, `message`（≤ 120 字） | 不可恢复错误，**发完即关流**（不再发 `done`）；`message` 不含 key、堆栈、上游 URL 里的 query、本机绝对路径 |

`seq` 从 1 开始，每发一帧 +1。连接断开（客户端 abort）→ 捕获 `BrokenPipeError` / `ConnectionAbortedError` / `ConnectionResetError`，立刻停上游读数、释放、静默结束线程，不要刷 error 日志。

### 2.4 上游调用与工具循环

- 上游请求：`POST {base_url}/chat/completions`，头 `Authorization: Bearer {api_key}`、`Content-Type: application/json`、`Accept: text/event-stream`，`timeout=timeout_s`；body：

```json
{
  "model": "<config.assistant.model>",
  "messages": [...],
  "stream": true,
  "tools": [ ...6 个工具的 function schema... ],
  "tool_choice": "auto"
}
```

- 兼容两种上游：正常 SSE（`data: {...}` 行、`data: [DONE]` 结束）**以及**忽略 `stream` 直接返回整段 JSON 的非流式上游（解析成等价的 delta + tool_calls）。`data:` 冒号后可能没有空格，要容错。
- 工具循环（最多 `max_tool_rounds` 轮，默认 6）：
  1. 调上游 → 消费流：`choices[0].delta.content` → 剥离情绪标签后按 `delta` 发；`choices[0].delta.tool_calls[]` 按 `index` 累积 `id/name/arguments`。
  2. 本轮流结束：若 `finish_reason == "tool_calls"`（或收到了完整工具调用），先把这些调用记入会话历史（assistant 消息带 `tool_calls`），对每个调用按顺序：发 `tool_call` → 执行 → 发 `tool_result` → 追加 `{role:"tool", tool_call_id, content}` 到历史 → 进入下一轮上游调用。
  3. 若本轮流以正文结束（`stop`）且无工具调用 → 发 `done{finish:"ok"}`，关流。
  4. 超过 `max_tool_rounds` 仍有工具调用 → 发 `error{code:"TOO_MANY_ROUNDS", message:"工具调用轮数过多，已停止"}`，关流。
- 上游异常映射（`error` 事件的 `code`）：连不上/DNS/超时 → `TIMEOUT` / `UPSTREAM`；上游 401/403 → `AUTH`（message「API Key 无效或无权限」）；429 → `RATE_LIMIT`；上游 4xx（如模型不支持 tools）→ `UPSTREAM`，message 里只保留上游 `error.message` 的前 100 字并过一遍脱敏（替换 key、去 URL、去路径）；上游 5xx → `UPSTREAM`。网络异常一律不得让线程抛未捕获异常或写 500 到已开始 SSE 的连接。
- **会话历史**：进程内 `dict[id -> messages]`（messages 含 `system`(内置)、`user`、`assistant`、`tool`）。加锁；每会话保留最近 ≤ 40 条且总字符 ≤ ~60k（超了从最早的 user 开始丢，保留 system）；空闲 TTL 30 分钟；会话数上限 32（LRU 淘汰）；`/api/assistant/reset` 清空。**服务重启丢历史可接受**（前端刷新 = 新会话）。
- **内置系统提示词（中文，后端写死）**：身份为「无限音乐下载器」的 AI 助手；只能通过给定工具操作软件，不编造歌名/歌手/rid/下载结果/任务状态；用户只给模糊需求（如「帮我搜一些 xx 风格的歌」）时先用 `search_music`/`search_album` 搜，再把候选列给用户；**创建下载任务前必须用户已明确表达下载意图（或你在上一轮已说明将下载哪些并得到同意）**，单次 `download_song`/`download_album` 最多 20 首，整张专辑下载需用户明确说「整张/全部」；下载任务创建后用 `get_job_status` 查一次并如实汇报（可能仍在队列/进行中，**不要谎称已完成**）；已有任务在跑时创建新任务返回 BUSY 要如实告知；回复简洁中文、优先列歌名/歌手/时长/rid，默认 ≤ 120 字；正文之外可选用 `<mood>happy|shy|surprised|thinking</mood>` 之类情绪标签表达情绪（可选，不写入正文）。
- **情绪标签剥离**：模型可能输出 `<mood>xx</mood>`（标签可能被拆在两个 delta chunk 里）。后端用逐字符状态机缓冲（遇到 `<` 开始可疑缓存，确认是 `<mood>`/`</mood>` 吃掉并转 `emotion`，否则原样吐出），保证 **`delta` 文本里永远不出现 `<mood` / `</mood>`**；值不在 9 cue 白名单直接丢弃。若实现成本高，可以在系统提示词里关掉标签（不发标签），但剥离逻辑仍要能兜底（模型可能自发输出）。

**工具定义（6 个，名字固定，不再多给）**：

| 工具 | 参数（JSON Schema） | 执行 | SSE 摘要示例 |
|---|---|---|---|
| `search_music` | `{keyword:string, page?:int=1, size?:int=12(1..20)}` | 复用 `kuwo.search_music(keyword, page, size)`（与 `/api/search/song` 同一条路径，字段 `_song_public` 同款：`rid, name, artist, album, duration, has_lossless...`） | `summary`：「找到 N 首」；`count=N` |
| `search_album` | `{keyword:string, page?:int=1, size?:int=12(1..20)}` | 复用 `/api/search/album` 那条 `kuwo.search_album` 路径 | 「找到 N 张专辑」；`count=N` |
| `search_lyric` | `{q:string, limit?:int=10(1..20)}` | 复用 `/api/search/lyric` 的 `kuwo.search_lyric` | 「匹配 N 首」；`count=N` |
| `download_song` | `{rid:string, name?:string, artist?:string}` | 复用 `POST /api/job` `kind:"song"` 的同一套 job 创建函数（`song:{rid,name,artist}`、`quality:"auto"`、`lyric:true`、`overwrite:false`）；成功返回新 Job 快照（`id/status/total`） | 「已创建下载任务：<歌名>」；`count=1` |
| `download_album` | `{albumid:string, name?:string, artist?:string, rids?:string[]}` | 用 `kuwo.get_album(albumid)` 取 `album + tracks`；给了 `rids` 就只保留这些曲目（校验都 ∈ tracks）；走 `kind:"album"` 的同一套 job 创建函数；`rids` 上限 20 首（超过 20 首的整张专辑→返回失败，让模型请用户确认后分批/取消） | 「已创建专辑任务：<专辑名>（N 首）」 |
| `get_job_status` | `{id?:string}` | 无 `id` → 等价 `GET /api/jobs` 的最近 12 条摘要；有 `id` → 等价 `GET /api/job?id=` | 「任务进行中 3/10」或「队列空闲」 |

- 工具执行**直接调 server 内已有函数**（不要子进程、不要 `urllib` 再请求自己端口，避免嵌套死锁）；创建 Job 遇 BUSY/409 等价错误 → 工具返回 `{ok:false, error:"已有下载任务在跑，请等待完成或取消后再试"}`。
- 回传给模型的工具结果要**裁剪**：搜索类最多 Top 8 条（每首只留 `rid,name,artist,album,duration,has_lossless`；专辑只留 `albumid,name,artist,releaseDate,trackCount`），整个 `content` ≤ 3500 字；job 类只留 `id,status,kind,name,done,total,failed,error`（字段名以 `Job.snapshot()` 实际为准，挑摘要字段）。
- 工具内容进 `tool_call.args` 时再过一遍脱敏（`download_*` 参数本身只有 rid/name/albumid，不含路径；**绝不放 key**）。
- 搜索 0 结果：工具照常返回 `ok:true, count:0`，并提示模型如实说没找到。
- 并发：每个 chat 请求独立线程（`ThreadingHTTPServer` 现成支持）；会话 dict 加锁；流式期间不要持有 `JOBS_LOCK` 或配置锁。

### 2.5 `/api/agent/guide`

- `version` 自动变为 `1.4.0`（`APP_VERSION`）；`endpoints` 追加 `/api/assistant/config`(GET/POST)、`/api/assistant/chat`(POST SSE)、`/api/assistant/reset`(POST)、若实现则 `/api/assistant/models`(POST)；`capabilities` 追加第 6 条「AI 对话框（v1.4.0）：界面内置对话面板（vendored deep-chat），用户自备 OpenAI 兼容 API，通过工具调用（search_music / search_album / search_lyric / download_song / download_album / get_job_status）完成搜索、下载与任务查询；API Key 只存本机 config.json、永不下发前端」；新增 `"assistant"` 对象描述端点与 6 个工具名（**不含任何示例 key / 真实地址**）。MCP 工具仍 10 个，不新增。

---

## 三、前端（`desktop/web/`）

### 3.1 现成开源项目选型（已核实，2026-12-25）

| 用途 | 项目 | 版本 / 许可 | 取用文件 | 说明 |
|---|---|---|---|---|
| **聊天 UI（移植，不自研）** | `https://github.com/OvidijusParsiunas/deep-chat`（npm 包 `deep-chat`） | **v2.5.1 / MIT** | `dist/deepChat.bundle.js`（386,971 B；ESM；自注册 `<deep-chat>` 自定义元素；无外部 import，单文件自包含） | vendor 到 `desktop/web/vendor/deep-chat/`，离线加载、**禁 CDN**。备选：`dist/deepChat.js`（784,667 B，未压缩 ESM） |
| 看板娘占位（自研，契约 §5/§9） | 本仓库 | — | `mascot/mascot_bus.js`、`mascot/renderer_placeholder.js` | 不是聊天 UI，是契约预留的事件总线 + 占位渲染器，必须自研且零依赖 |

**`deep-chat` 采用依据（已核实）**：MIT；自带消息气泡（用户/AI 分色）、输入框、发送/停止按钮、流式文本渲染、加载气泡、错误气泡、自动滚动、Markdown（内置 remarkable，可关）、细粒度样式对象（`style` / `messageStyles` / `textInput.styles` / `submitButtonStyles`）；**`connect.handler(body, signals)` + `connect.stream: true` 是官方支持的自定义流接口**：`signals.onOpen()`、`signals.onResponse({text})` 逐段追加、`signals.onResponse({error})`、`signals.onClose()`、`signals.stopClicked.listener`；`body.messages` 为 `{role, text}` 数组（配 `requestBodyLimits.maxMessages: 1` 只带最新一条）。所以**我们后端继续输出契约 §3 的自定义 SSE，前端写一个几十行的 handler 适配器喂给 deep-chat 即可**，不需要改 SSE 协议、不需要让 deep-chat 直连模型。

**来源与校验（写进 `vendor/deep-chat/README.md`）**：
- 下载地址：`https://cdn.jsdelivr.net/npm/deep-chat@2.5.1/dist/deepChat.bundle.js`（或 `https://unpkg.com/deep-chat@2.5.1/dist/deepChat.bundle.js`）
- `sha256 = 6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84`；大小 386,971 B（若来源不一致，以 npm 2.5.1 为准并在 README 记录实际哈希）
- `LICENSE`：从 `https://raw.githubusercontent.com/OvidijusParsiunas/deep-chat/main/LICENSE` 取（MIT，Copyright (c) 2024 Ovidijus Parsiunas），放 `vendor/deep-chat/LICENSE`
- deep-chat 内置依赖均为 MIT（已核实）：`remarkable`（MIT, Jon Schlinkert）、`speech-to-element`（MIT, Ovidijus Parsiunas）、`@microsoft/fetch-event-source`（MIT, Microsoft）——在 `THIRD_PARTY_NOTICES.md` 一并列明
- 可另存 `https://raw.githubusercontent.com/OvidijusParsiunas/deep-chat/main/llms.txt` 为 `vendor/deep-chat/llms.txt` 作离线配置参考（文档用，可不随包）

**硬要求**：
- 离线可用：`<deep-chat>` 加载与运行不得产生任何外部网络请求（图标为内联 SVG；不启用会拉远程的功能/字体）。
- 先做**最小探针**：把 bundle 放进 `vendor/deep-chat/`，打开现有页面确认 `customElements.get('deep-chat')` 存在、组件能渲染出 shadow DOM 里的输入框。若在 WebView2 / 浏览器里跑不起来，**停下来回报错误与 console 输出**，不要偷偷改回自绘聊天 UI。
- **不要**自己写聊天气泡列表、输入框、流式打字机、停止按钮的 DOM/CSS——这些全部由 `<deep-chat>` 负责。
- **不要**启用 deep-chat 的直连模型能力（`directConnection` / `webModel` / `demo` 等）；API Key 只能在后端。
- deep-chat 的 shadow DOM 里用内联 `style` 对象，读不到页面 CSS 变量，所以颜色要在 JS 里写字面值（取下面现有色板）。

### 3.2 文件落点

| 路径 | 动作 | 内容 |
|---|---|---|
| `desktop/web/vendor/deep-chat/deepChat.bundle.js` | 新增（vendor） | deep-chat 2.5.1 单文件 ESM（386,971 B，sha256 见上） |
| `desktop/web/vendor/deep-chat/LICENSE` | 新增 | MIT 原文 |
| `desktop/web/vendor/deep-chat/README.md` | 新增 | 仓库地址 / 版本 / 来源 URL / sha256 / 内置依赖清单 / 本地替代升级方式 |
| `desktop/web/vendor/THIRD_PARTY_NOTICES.md` | 修改 | 追加 deep-chat 2.5.1 (MIT) 条目（含内置依赖） |
| `desktop/web/mascot/mascot_bus.js` | 新增（自研） | 契约 §5 的 `window.IMDMascot` + `resolveCue` + `window.__imdMascot` |
| `desktop/web/mascot/renderer_placeholder.js` | 新增（自研） | `id:'placeholder'` 占位渲染器（纯 DOM/CSS，无 canvas、无 RAF） |
| `desktop/web/index.html` | 修改 | 顶栏按钮、面板、`<deep-chat>` 装配、handler 适配器、工具活动条、设置表单、诊断、§8 emit |
| `desktop/web/vendor/lrc-file-parser/` | 不动 | — |

**不要创建**：`renderer_svg.js`、`renderer_cubism.js`、`assets/mascot/`、`vendor/mascot/`；不碰 `design/mascot/**`。

### 3.3 `index.html` 增量

- **脚本**：
  - mascot：在主脚本之前加两个经典脚本 `<script src="mascot/mascot_bus.js"></script>`、`<script src="mascot/renderer_placeholder.js"></script>`
  - deep-chat：`<script type="module" src="vendor/deep-chat/deepChat.bundle.js"></script>`（ESM 延迟执行；主脚本里用 `customElements.whenDefined('deep-chat').then(...)` 等它就绪后再赋属性/装 handler，**不要**在它注册前就给元素设 `connect`）
- **顶栏**：`.top-actions` 在「Agent 接入」旁加 `#btnAssistant`（图标 + 「AI 助手」），点击切换面板显示。
- **面板 `#assistantPanel`**：右侧抽屉（`position:fixed`，桌面宽 `min(640px, 100vw)`；z-index 高于现有内容；≤640px 全屏；不顶掉现有 player dock）。结构：
  - **两栏按契约 §4**：`grid-template-columns: clamp(200px, 22vw, 320px) minmax(0, 1fr)`；左侧 `[data-role="mascot-stage"]`，`aspect-ratio: 3/4`，`aria-hidden="true"`，`pointer-events:none`，实时带 `data-mascot-cue` 与 `data-mascot-renderer`；视口 < 900px 折叠为 64×64 头像槽（`data-collapsed="true"`，挪到右列头部，不占整行）。
  - **右列**（纵向 flex）：头部 → 工具活动条 `#assistantToolStrip` → `<deep-chat id="assistantChat"></deep-chat>`（`flex:1; min-height:0`）→ 设置覆盖层 `#assistantSettings`。
  - **头部**：标题「AI 助手」、当前模型名（截断）、「新对话」、「设置」、「关闭」。
  - **工具活动条**：默认隐藏；由 SSE `tool_call` / `tool_result` 驱动，单行胶囊，例：「正在搜索：晴天」「正在创建下载任务：晴天」「已创建：晴天 ✓」「查询任务 ✓」「失败 ✗ <error 前 40 字>」；`tool_result` 后 2.5s 自动收起（若期间新 `tool_call` 则继续更新）。**不往聊天流里插假消息**。
  - **设置覆盖层**（面板内视图，非新 modal）：`Base URL`（placeholder `https://api.example.com/v1`，提示「OpenAI 兼容接口地址，以 /v1 结尾」）、`API Key`（`type=password`；已有 key 时 placeholder「已保存，留空保持不变」，**永不回显**；旁边「清除密钥」按钮 → `clear_key:true`）、`模型`（文本框；若实现了 `/api/assistant/models`，加「拉取模型」按钮把结果放进 `<datalist>` 供选，失败 toast）、保存按钮 → `POST /api/assistant/config` → 成功 toast「已保存」、刷新 `configured` 并回到聊天；若 `configured=false` 提示还缺哪项。回车提交。
  - **未配置态**：打开面板直接显示设置层（文案「填写你自己的 OpenAI 兼容 API 后即可开始」），`<deep-chat>` 聊天不可用（隐藏或 `textInput.disabled = true`）；配置保存后展示聊天（空态提示可写在 deep-chat 自带的 `introMessage` 里或面板头部下方一行小字）。
  - **关闭面板**：只隐藏面板，**不销毁** `<deep-chat>` 与 mascot 总线（保留对话与状态）；Esc 关闭（若与现有 `Escape` 逻辑冲突则优先关闭最上层）。
- **`<deep-chat>` 装配（JS property 赋对象，不用 attribute 字符串）**：

```js
const chat = document.getElementById('assistantChat');
await customElements.whenDefined('deep-chat');

chat.connect = { stream: true, handler: createAssistantHandler() }; // 见下
chat.requestBodyLimits = { maxMessages: 1 };      // 只发最新一条用户消息（历史由后端按会话 id 维护）
chat.avatars = false; chat.names = false;
chat.images = false; chat.gifs = false; chat.audio = false; chat.mixedFiles = false;
chat.camera = false; chat.microphone = false; chat.speechToText = false; chat.textToSpeech = false;
chat.dragAndDrop = false;                         // 不要附件/拍照/录音/语音按钮
chat.textInput = { placeholder: { text: '输入消息，例如：帮我搜周杰伦的晴天…' }, characterLimit: 4000 };
chat.errorMessages = { displayServiceErrorMessages: true };   // 让 onResponse({error}) 显示错误气泡
chat.displayLoadingBubble = true;
chat.remarkable = { html: false, applyHTML: false, breaks: true };  // 模型正文按纯文本安全渲染，不执行 HTML
chat.style = { /* 深色底：background: '#11141b' 或透明、圆角、无外边框、字体继承、height: '100%' */ };
chat.messageStyles = {
  user: { bubble: { backgroundColor: '#ffb02e', color: '#1b1304', ... }, outerContainer: { ... } },
  ai:   { bubble: { backgroundColor: 'rgba(255,255,255,.06)', color: '#f3f5f9', ... } },
  // 其它容器/间距按现有 UI 观感调，用下面的色板字面值
};
chat.textInput.styles = { container: { ... }, text: { ... } };
chat.submitButtonStyles = { submit: { /* 琥珀色圆角按钮 */ }, stop: { /* 同尺寸 */ } };
```
  色板（取自 `index.html` 现有 CSS 变量，写进 style 对象时用字面值）：`--bg0 #0b0d12`、`--bg1 #11141b`、`--text #f3f5f9`、`--muted #9aa4b5`、`--dim #6f7a8c`、`--line rgba(255,255,255,.09)`、`--line2 rgba(255,255,255,.15)`、`--accent #ffb02e`、`--accent2 #ff7a00`、`--ink #1b1304`、`--ok #3ddc97`、`--bad #ff6b6b`、面板底 `#141821`、圆角 12–16px。
  属性名以上表为准（来自 deep-chat 2.5.1 的 `llms.txt` 类型）；若实测某属性不生效/有默认开启的按钮，查 `vendor/deep-chat/llms.txt` 修正。**验收时必须确认输入区没有附件/图片/相机/麦克风/语音按钮**。

- **handler 适配器（核心）**：

```js
// 会话 id：crypto.randomUUID?.() || (Date.now().toString(36) + Math.random().toString(36).slice(2))
function createAssistantHandler() {
  return (body, signals) => {
    const msgs = Array.isArray(body && body.messages) ? body.messages : [];
    const last = msgs[msgs.length - 1] || {};
    const message = String(last.text || '').trim();
    const ac = new AbortController();
    let closed = false;
    const close = () => { if (!closed) { closed = true; assistant.busy = false; signals.onClose(); } };
    if (!message) { signals.onResponse({ error: '消息为空' }); close(); return; }

    assistant.busy = true;
    assistant.lastSeq = 0;
    hideToolStrip();
    emitCue({ cue: 'thinking', source: 'assistant' });     // 发送即 thinking
    signals.onOpen();                                      // 关掉加载气泡，进入流式
    signals.stopClicked.listener = () => ac.abort();       // deep-chat 的停止按钮

    fetch('/api/assistant/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: conversationId, message }),
      signal: ac.signal,
    }).then(async (res) => {
      const ct = (res.headers.get('content-type') || '').toLowerCase();
      if (!res.ok || !ct.includes('text/event-stream')) {
        let err = '请求失败（' + res.status + '）';
        try { const j = await res.json(); err = j.error || err; } catch (_) {}
        signals.onResponse({ error: err });
        emitCue({ cue: 'error', source: 'assistant', text: String(err).slice(0, 40) });
        close(); return;
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder('utf-8');
      let buf = '', sawDone = false, lastTool = '', lastWasSearching = false;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
          const data = frame.split('\n').filter(l => l.startsWith('data:')).map(l => l.slice(5).trimStart()).join('\n');
          if (!data) continue;
          let evt; try { evt = JSON.parse(data); } catch (_) { continue; }
          if (typeof evt.seq === 'number') assistant.lastSeq = evt.seq;
          assistant.lastEventType = evt.type;
          switch (evt.type) {
            case 'delta':
              signals.onResponse({ text: String(evt.text || '') });   // deep-chat 流式追加
              break;
            case 'tool_call':
              lastTool = evt.name || '';
              showToolCall(evt);                                      // 工具活动条
              if (lastTool.startsWith('search_')) { lastWasSearching = true; emitCue({ cue: 'searching', source: 'assistant' }); }
              else if (lastTool.startsWith('download_')) { lastWasSearching = false; emitCue({ cue: 'working', source: 'assistant' }); IMDMascot.setBaseline('working'); }
              else { lastWasSearching = false; emitCue({ cue: 'thinking', source: 'assistant' }); }
              break;
            case 'tool_result':
              showToolResult(evt);
              if (evt.ok === false) emitCue({ cue: 'error', source: 'assistant', text: String(evt.error || '').slice(0, 40) });
              else if (lastWasSearching && evt.count === 0) emitCue({ cue: 'surprised', source: 'assistant' });
              lastWasSearching = false;
              break;
            case 'emotion':
              emitCue({ cue: evt.cue, source: 'assistant', intensity: evt.intensity }); // 白名单外由 bus 丢弃
              break;
            case 'error':
              signals.onResponse({ error: String(evt.message || '出错了') });
              emitCue({ cue: 'error', source: 'assistant', text: String(evt.message || '').slice(0, 40) });
              sawDone = true;
              break;
            case 'done':
              sawDone = true;
              if (evt.finish === 'ok') emitCue({ cue: 'happy', source: 'assistant', text: '搞定' });
              else if (evt.finish === 'error') emitCue({ cue: 'error', source: 'assistant' });
              if (lastTool.startsWith('download_')) refreshBaselineFromJobs();   // fetch('/api/jobs') 一次：有 running/queued → baseline working，否则 idle
              break;
          }
        }
      }
      if (!sawDone) signals.onResponse({ error: '连接中断，回复可能不完整' });   // 协议要求 done|error 收尾
      close();
    }).catch((e) => {
      if (e && e.name === 'AbortError') { /* 用户点停止：不加错误气泡 */ }
      else { signals.onResponse({ error: '无法连接到本地服务，请确认服务仍在运行' }); emitCue({ cue: 'error', source: 'assistant' }); }
      close();
    });
  };
}
```

  注意：
  - `delta` 逐段 `signals.onResponse({ text })` 喂给 deep-chat 即可，不要自己累加再一次性塞。
  - `tool_call` / `tool_result` **不进聊天流**，只更新工具活动条 + mascot emit（契约 §3 映射表）。
  - 一次 `fetch` 结束/abort 后必须保证 `signals.onClose()` 恰好调用一次（否则停止按钮不恢复）；`signals.onResponse({error})` 与 `onClose` 的先后以 deep-chat 实际行为为准，实测确认错误气泡能显示且输入恢复可用。
  - 「新对话」：`chat.clearMessages()`；`fetch('/api/assistant/reset', {POST, body:{id:conversationId}})`（失败忽略）；生成新 `conversationId`；清空工具条；`IMDMascot.setBaseline('idle')` + `emit idle`；`assistant.messages` 随 `chat.getMessages()` 取。
  - 输入监听（可选）：`chat.onInput = ({content}) => { const t = String(content?.text||'').trim(); emitCue(t ? {cue:'listening', source:'assistant', ttlMs:0} : {cue:'idle', source:'assistant'}); }`；若触发过频或行为不稳，只保留「发送→thinking、done→happy、失败→error」三类即可，并在交付里说明。
  - `refreshBaselineFromJobs()`：`fetch('/api/jobs').then(r=>r.json())`，若 `jobs.some(j => j.status==='running'||j.status==='queued')` → `IMDMascot.setBaseline('working')`，否则 `'idle'`。
  - 面板内代码不要使用任何外部 URL。

- **诊断**：新增 `window.__imdAssistant`（只读快照；测试与验收用）：

```js
window.__imdAssistant = {
  engine: 'deep-chat', deepChatVersion: '2.5.1',
  get open() {}, get configured() {}, get model() {}, get busy() {},
  get lastSeq() {}, get lastEventType() {},
  get messages() { /* chat.getMessages() 或 [] */ },
};
```

  保持现有 `window.__imdPlayer` 不变。

### 3.4 看板娘占位（按契约 §5/§9 自研，不作聊天 UI）

| 路径 | 内容 |
|---|---|
| `desktop/web/mascot/mascot_bus.js` | `window.IMDMascot`：`{version:'1.0', bus:{emit, on}, setBaseline, getState, registerRenderer, mouth}`；纯函数 `resolveCue(prev, evt, baseline, now)`；`window.__imdMascot` 只读快照 `{version, renderer, state, baseline, history, droppedCount}`（`history` 最近 20 条 `{cue, source, accepted, at}`）。9 个 cue、优先级、默认 TTL、R1–R4 规则、宽容校验、「非法 cue 丢弃并只 warn 一次」全部按契约 §2。`registerRenderer` 先 `unmount()` 旧渲染器再 `mount()` 新渲染器到当前 stage；`mount` 抛错 / rejected → 自动回落 `placeholder`，仅 `console.warn` 一次，不弹窗、不抛未捕获异常。`mouth()` 无实现时 no-op。 |
| `desktop/web/mascot/renderer_placeholder.js` | `id:'placeholder'`：`mount(stageEl)` 在槽内创建 `[data-mascot-placeholder]`（纯 DOM/CSS：当前 cue 的中文短词 + 一个随 cue 变色的圆点，如 待机/在听/思考中/搜索中/处理中/完成/咦/出错/害羞）；`apply(state)` 更新槽的 `data-mascot-cue` 与词；`unmount()` 清空槽、可重复调用。**无 `<canvas>`、无 RAF、无定时器**。 |

- **mascot 轴事件映射**：已在 §3.3 handler 中体现（发送→thinking；`search_*`→searching；`download_*`→working+baseline；`tool_result.ok=false`→error；`searching` 后 `count===0`→surprised；`emotion`→cue；`done.ok`→happy；`error`/`done.error`→error）。`emitCue(evt)` 内部 `try { window.IMDMascot && IMDMascot.bus.emit(evt) } catch (_) {}`。
- **应用事件触发源**（契约 §8；**只在现有回调末尾追加** `try { ... emitCue({...}) } catch (_) {}`，**不改任何原逻辑/返回值**）：
  - 搜索提交（单曲/专辑/歌词）→ `searching`；有结果 → `happy`（`text:'找到 N 首'` / `'找到 N 张'`）；0 结果 → `surprised`；catch/失败 → `error`
  - `POST /api/job` 成功 → `working` + `setBaseline('working')`
  - 现有任务轮询发现全部结束（无 running/queued）→ `setBaseline('idle')` + 本轮有完成 → `happy`、有失败 → `error`
  - **播放/试听不 emit**（契约规定）；`<audio>` error → `error`（若容易挂）
  - 若某处挂不上去或拿不准行为会变，**宁可不挂**，并在交付说明/验收记录里列明「§8 未接的触发源」。

---

## 四、版本与文档同步

- 版本 `1.3.0` → `1.4.0`：`desktop/server.py`（`APP_VERSION`）、`desktop/mcp_server.py`（`APP_VERSION`）、`desktop/install.py`（安装信息 version）、`index.html` 页脚/版本显示、`imd.py` / `kwdl.py` / `agent_client.py` 里若有版本字段一并改。**`APP_ID`、`MCP_KEY`、10 个 MCP 工具、现有 CLI 命令、端口发现逻辑、SSE 事件名与字段名都不变**。**不新增 MCP 工具，不新增 CLI 子命令**（对话框是界面能力）。
- 文档更新：
  - `README.md`：能力列表/特性加「AI 助手对话框（自备 OpenAI 兼容 API，工具调用搜歌/下载/查任务；聊天 UI 基于 vendored deep-chat v2.5.1, MIT）」；版本号
  - `AGENTS.md`：第 1 节版本→`1.4.0`；端点表加 `/api/assistant/*`；能力说明加 AI 对话框（key 只存本机、永不下发、不新增 MCP 工具/CLI）；技术栈提到 `vendor/deep-chat`（离线）
  - `desktop/AGENT.md`、`desktop/README.md`：同步（含 `vendor/deep-chat/` 目录说明、升级 vendor 的方式）
  - `agents/HTTP_API.md`：新开一节写 `/api/assistant/*`：四个端点、SSE 六事件全集与字段、错误码、脱敏规则、curl + `fetch` 示例（注明不能用 `EventSource`；说明前端用 deep-chat handler 消费该 SSE）
  - `docs/决策记录.md`：追加第 15 条（v1.4.0：对话框落地、`/api/assistant/*` 定名、聊天 UI 移植 **deep-chat v2.5.1（MIT，sha256 记入）**、占位渲染器/总线落地、看板娘仍只占位、不打包）
  - `docs/对话框与看板娘预留契约.md`：变更记录追加 **v1.2**（v1.1 已落 vendor 排除/占位期限定/非目标补注，勿改 v1.1 条目）：路径定为 `/api/assistant/{chat,config,reset,models}`；`mascot_bus.js` / `renderer_placeholder.js` 已实现；**聊天面板 UI 采用 vendored `deep-chat` v2.5.1（MIT）**（事件/SSE/版面/接口均不变）
  - `desktop/web/vendor/THIRD_PARTY_NOTICES.md`：追加 deep-chat 2.5.1 (MIT) 及内置依赖（remarkable、speech-to-element、@microsoft/fetch-event-source，均 MIT）与 LICENSE 存放位置
  - `DISCLAIMER.md`：加「AI 助手使用用户自备的第三方 API：API Key 仅保存在本机 `config.json`，不上传本软件服务器；对话内容会发送到用户配置的 API 服务商，费用与合规由用户自负」+ 第三方组件（deep-chat, MIT）声明
  - `docs/最终打包计划.md`：**`desktop/web/vendor/deep-chat/` 必须随包**（否则打包后对话框加载失败）；若列了 web 文件清单/排除项，补 deep-chat 与 `desktop/web/mascot/`；`config.json`（含 key）不入包；离线验证清单加「对话框打开、deep-chat 渲染、发一条消息」
  - **新建 `docs/验收记录-v1.4.0.md`**：对照 §五/§六逐条记录 实测命令/结果/证据（含跳过项及原因；写明 deep-chat 版本/哈希/来源）
- **任何文档、测试、注释里都不写真实 key。**

---

## 五、测试

1. **现有回归**：`tests/` 全部 50 项继续通过（按项目现有方式跑，例如 `python -m unittest discover -s tests`）；现有前端自测（若脚本在仓库内/本机环境可用）不回归。
2. **新增 `tests/test_assistant_api.py`**（`unittest` + 标准库；在测试进程里起一个**假上游** `ThreadingHTTPServer` 当 OpenAI 兼容服务，脚本化返回 SSE / 非流 JSON）：
   - `GET /api/assistant/config`：默认未配置、`has_key:false`、响应体里搜不到任何 key 字样
   - `POST /api/assistant/config`：保存→`configured:true`；`api_key` 省略/空串保留旧值；`clear_key:true` 清空；非法 `base_url`（`file:///` 等）→ 400；其他字段（`out_dir`/`port`）不被破坏；**响应体与错误 message 不含 key**
   - 未配置时 `POST /api/assistant/chat` → 400 JSON `NOT_CONFIGURED`（非 SSE）；空消息→400；长度超限→400；非法 id→400；同 id 并发→409（可用慢假上游触发）
   - SSE 正常回合：假上游第一轮返回 `tool_call search_music`（name/arguments 分多 chunk 下发），第二轮返回两段 `delta` + `done`；断言：事件序列 `tool_call → tool_result → delta → delta → done`、`seq` 严格 1,2,3…、`tool_call.args` 为对象且无 key/绝对路径、`done` 后连接关闭（读到 EOF）、`tool_result.count` 正确、`tool_result` 不含完整结果数组
   - 情绪标签：假上游输出 `你<mo`+`od>shy</mood>好` 之类的跨 chunk 拆分；断言 `delta` 拼接后正文为「你好」、中间出现 `emotion{cue:'shy'}`；非法标签值被丢弃
   - `download_song`：断言创建了 Job（`JOBS` 里有新任务 / Job 创建函数可 patch，或真 rid 创建后取消清理）；BUSY 场景返回 `ok:false`
   - 上游 401 → `error{code:'AUTH'}` + 关流；上游 500 → `error{code:'UPSTREAM'}`；上游超时（假上游 sleep 超过 `timeout_s`，测试里把 `timeout_s` 调小）→ `error`；key 不出现在任何 `error.message` 中
   - `max_tool_rounds` 设为 2、假上游每轮都返 `tool_call` → `error{code:'TOO_MANY_ROUNDS'}`
   - `POST /api/assistant/reset` 后同 id 再聊，假上游收到的 `messages` 里不再有旧内容
   - （若实现 `/api/assistant/models`）成功透传 `id/owned_by/tool_call`、失败 502 不泄 key
   - 测试后恢复 `config.json` 原样（备份/还原或临时 `CONFIG_PATH`），不把测试 key 留在本机配置里
3. **新增 `tests/test_mascot_contract.py`**：
   - 静态扫描：`desktop/web/index.html` 与 `desktop/web/mascot/*.js`（**排除 `vendor/` 目录**）不得出现 `live2d` / `pixi` / `cubism` / `<canvas` / `cdn.` 等（大小写不敏感；注意别在注释里写这些词导致测试自爆）；`index.html` 引用 `mascot/mascot_bus.js` 与 `mascot/renderer_placeholder.js`；存在 `data-role="mascot-stage"`、`data-mascot-cue`、`data-mascot-renderer`、`window.__imdMascot`、`window.__imdAssistant`、`deep-chat` 字样
   - **vendor 校验**：`desktop/web/vendor/deep-chat/deepChat.bundle.js` 存在且 sha256 == `6844eaf354e19d50dcdd8ee78968d6ae32ccd4b9f15a883902d60e93d69caf84`（或与 `vendor/deep-chat/README.md` 记录的哈希一致）、包含 `customElements.define("deep-chat"`；`LICENSE` 含 `MIT License`；`THIRD_PARTY_NOTICES.md` 含 `deep-chat`；`index.html` 以本地相对路径 `<script type="module" src="vendor/deep-chat/deepChat.bundle.js"` 加载；`index.html` 中不存在 `http://` / `https://` 的 `<script src` / `<link href` 外链；`index.html` 不含 `directConnection`、`webModel`
   - 行为（node v22 本机可用，subprocess 调 `node -e`，无 node 时 `skipTest`）：给 `window`/`document`/`console` 搭最小桩加载 `mascot_bus.js`，直接测 `resolveCue`（纯函数、传 `now`）：R1 同/高优先级覆盖；R2 低优先级不打断；R3 TTL 到期回落 baseline；R4 `ttlMs=0` 不回落；同值按新事件胜出；非法 cue 被丢弃且只 warn 一次；history ≤ 20；`getState()` 返回深拷贝
   - 渲染器降级：`registerRenderer({id:'broken', mount(){throw new Error('x')}})` → 回落 `placeholder`、仅 1 次 warn、无未捕获异常；连续两次 `unmount()` 不报错（如能在 node 桩里跑；否则放前端自测）
4. **前端 / 真实窗口验收**（用本仓库既有的无头 / WebView2 自测方式；当前 Agent 无此能力时在验收记录标「跳过 + 原因」，其余自动化照做；不必全量重跑 50 项）：
   - 最小探针：`customElements.get('deep-chat')` 存在；`<deep-chat>` 渲染出 shadow DOM 输入框；禁用项确认（输入区无附件/图片/相机/麦克风/语音按钮）；离线（Network 无外部请求）
   - 打开面板（未配置态）→ 保存配置 → 发一条消息 → 气泡流式出现 + 工具活动条出现 → 停止 → 新对话 → 关闭再开（对话保留）→ 390px 无横向溢出且 stage 折叠为 64×64 → 全程 0 `console.error`、0 未捕获异常；用 `window.__imdAssistant` / `window.__imdMascot` 做断言
5. 不打包 exe、不跑安装器、不发布、不 `git commit/push`（除非用户另行要求）。

---

## 六、真实接口调试（用户自己接入的是 Magpie 网关）

用户实际会用自己的 **Magpie（喜鹊）本地网关** 做最后联调；实现方自测时也可直接用它当上游（本机正在运行，2026-12-25 探测版本 `0.1.7217`）：

| 项 | 值 |
|---|---|
| OpenAI 兼容 Base URL | `http://127.0.0.1:3425/v1`（探测：`curl http://127.0.0.1:3425/api/hello` → `{"name":"magpie","version":"0.1.7217"}`） |
| API Key | 本机回环接受**任意非空字符串**（如 `magpie`；不是厂商 key）。若 Magpie 本机配置了网关密钥则用真 key |
| 模型 | **必须带前缀原样填**，以 `GET http://127.0.0.1:3425/v1/models`（`Authorization: Bearer magpie`）或 `magpie models` 实查为准；选 `tool_call: true` 的，如 `deepseek-api/deepseek-v4-pro`、`auto/deepseek-v4.1-flash`、`group/all-free-models` |
| 协议 | `POST {base_url}/chat/completions`（OpenAI Chat Completions，`Authorization: Bearer`，支持 `stream` 与 `tools`） |

- 测试配置只写本机运行时 `desktop/config.json`（已 gitignore）：`assistant.base_url=http://127.0.0.1:3425/v1`、`assistant.api_key=magpie`、`assistant.model=<实查到的 id>`；**不要动 `out_dir`/`port`**；代码默认值与仓库任何文件里不要出现这些测试值（文档可写「例如本机 Magpie 网关」作为举例）。
- 已知坑：本机代理（Clash/Surge 等）可能把 `127.0.0.1:3425` 劫走 → 502/超时，先在本机 `curl http://127.0.0.1:3425/api/hello` 确认；Magpie 没在运行 → 连接拒绝；模型不支持 tools → 上游 4xx，换 `tool_call:true` 的模型；首 token 可能较慢，前端超时/中断按后端 `timeout_s` 与用户点停止控制。
- **真实链路验收清单**（逐条写进 `docs/验收记录-v1.4.0.md`，附命令/截图或快照 JSON）：
  1. 保存配置后 `GET /api/assistant/config` 无 key；`config.json` 里存在 `assistant.api_key`（仅本机）
  2. 发「帮我搜一下 周杰伦 的 晴天」→ SSE 见到 `tool_call(search_music)` → `tool_result(ok,count≥1)` → `delta…` → `done(ok)`；deep-chat 气泡里出现中文回复、工具活动条出现「找到/已创建」类提示后收起；`data-mascot-cue` 经历 `thinking → searching → happy`
  3. 发「看看现在有没有下载任务」→ `get_job_status` 正常返回队列概况
  4. （可选，**谨慎**）发「把刚才第一首下载下来」→ `download_song` 创建真实 Job（`GET /api/jobs` 数量 +1）→ 任务完成后 `get_job_status` 显示完成。只下 1 首；若不想写盘可跳过本条，用自动化测试覆盖 Job 创建，并在记录里写「真实下载跳过 + 原因」
  5. 发「搜一下 完全不存在的歌名 zzzzzzz」→ 模型如实说没找到，不编造
  6. 把模型名改错 / 停掉 Magpie / key 改错 → SSE `error` + deep-chat 错误气泡（message 不泄 key）；改回即恢复
  7. 点「停止」→ 流中断、无残留请求、`busy=false`、输入恢复可用
  8. 视口：桌面 `stage` 宽 200–320 且 3:4；390px 折叠 64×64、无横向溢出；0 `console.error`、0 未捕获异常
- **真实性红线**：Magpie 不可用或被拦截导致真实调用失败时，如实写「真实 Magpie 未通过 + 阻塞原因」，不得用假上游的通过结果冒充真实链路通过。

---

## 七、硬边界（不做清单）

- **不做任何 Live2D 相关**：不引入 pixi / l2d-widget / live2dcubismcore / Cubism / `<canvas>` / SVG 分层动画 / 表情差分 / 视差 / 眨眼 / 呼吸 / 口型驱动（`mouth()` 仅保留空接口）；不建 `renderer_svg.js`、`renderer_cubism.js`、`assets/mascot/`、`vendor/mascot/`；不改 `design/mascot/**`。
- **聊天 UI 必须用 vendored `deep-chat`（MIT）**：不要自绘气泡/输入框/流式渲染/停止按钮；不要用 deep-chat 的 `directConnection` / `webModel` / 把 key 放前端；不要引 CDN / 运行时远程字体 / 远程图片。前端除 `deep-chat`（＋既有 `lrc-file-parser`＋自研 mascot 两文件）外不引其它第三方库；不引入 React/Vue/构建工具。Python 侧保持零第三方包。
- 不做 TTS / 语音输入 / 图片或文件上传 / 多会话列表 / 对话落盘 / 云同步 / 联网搜索工具 / 让模型改配置或改 `out_dir`（模型只能用 6 个工具）。
- 不改 MCP（仍 10 工具）、不新增 CLI 子命令、不改现有搜索 / 下载 / 播放 / 任务队列的接口语义与「同一时间 1 个下载任务」规则。
- 不改现有 CSS 变量语义（只追加新 class）；不动 `_private/`；不打包 exe、不做 Android 实现（接口保持纯 HTTP+SSE 以便将来 Android WebView 复用；deep-chat 在 Android WebView 同样可用）。
- 不把 API Key 写进仓库任何文件、日志、测试输出、文档、验收记录；不带 key 的 `config.json` 样例才可入文档。

---

## 八、交付时回给用户的内容

1. 变更/新增文件清单（含 `vendor/deep-chat/` 的版本、来源、sha256、LICENSE、notices）
2. 端点与 SSE 事件对照表（确认与契约 §3 一致）、6 个工具名与参数；deep-chat 的配置摘要（handler 适配器、禁用的功能项、样式映射）
3. 验收摘要：现有 50 项回归结果、新增 `test_assistant_api.py` 与 `test_mascot_contract.py` 结果、前端/窗口检查结果（含「deep-chat 离线渲染、禁用按钮检查」）、**真实 Magpie 每条的成功/跳过/失败及原因**（指向 `docs/验收记录-v1.4.0.md`）
4. 未做/遗留项（如 `/api/assistant/models` 是否实现、契约 §8 哪些触发源未接、真实下载是否跳过）
5. 用户手动接入步骤：顶栏「AI 助手」→ 设置 → Base URL 填自己的 OpenAI 兼容地址（Magpie 用 `http://127.0.0.1:3425/v1`）→ Key（Magpie 本机任意非空）→ 模型（`magpie models` 里带前缀的 id）→ 保存 → 发消息即可
