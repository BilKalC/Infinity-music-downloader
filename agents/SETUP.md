# 多 Agent 接入配置

**Infinity Music Downloader（无限音乐下载器）** 的所有 Agent 共享同一个本地服务（默认 `127.0.0.1:8765`，被占用自动顺延，自动发现）和同一个任务队列。
MCP、CLI、HTTP 三种入口等价；**推荐 shell-capable Agent 优先用 CLI（`imd.py`）**，最稳定、不依赖 MCP 热加载。

全入口能力：音乐搜索与下载（单曲/多选批量）、专辑搜索与下载、按歌词搜歌名、下载管理与配置、播放列表（命名歌单，混合本地与在线曲目，含 `download_playlist`）。
MCP 共 **18 个工具**：`search_album`、`get_album`、`download_album`、`search_song`、`download_song`、`search_lyric`、`get_job_status`、`cancel_job`、`get_config`、`set_out_dir`，以及 8 个播放列表工具 `list_playlists`、`get_playlist`、`create_playlist`、`add_to_playlist`、`remove_from_playlist`、`rename_playlist`、`delete_playlist`、`download_playlist`（`delete_playlist` 调用前请先向用户确认）。

> 配置键名保持不变：WorkBuddy `kuwo-downloader`；dsh `infinity-music-downloader-mcp`（`serverName: infinity-music-downloader`）。只更新描述与入口说明，不要改名，以免破坏已有注册。

## 通用前置

```bash
python imd.py ping --json
```
返回 `{"ok": true, "http_base": "http://127.0.0.1:<实际端口>"}` 即表示服务可用；若未运行会自动拉起。实际端口以 `http_base` 为准；下载目录可通过设置页或 `python imd.py set-dir <绝对路径> --json` 修改。

## WorkBuddy

在 `C:/Users/<你的用户名>/.workbuddy/mcp.json` 的 `mcpServers` 中合并（已写入）：

```json
"kuwo-downloader": {
  "type": "stdio",
  "command": "C:\\Users\\<你的用户名>\\AppData\\Local\\Programs\\Python\\Python312\\python.exe",
  "args": ["<仓库路径>\\desktop\\mcp_server.py"],
  "env": {},
  "description": "Infinity Music Downloader（无限音乐下载器）：单曲/专辑/歌词搜歌与下载、任务队列管理（本地服务共享队列）"
}
```
新会话生效，或在连接器页信任。模板见 `workbuddy-mcp.json`（键名 `kuwo-downloader` 保持不变）。

## dsh

在 `C:/Users/<你的用户名>/.dsh/cordis.patch.yml` 追加一条 `@deepseek-ai/dsh-mcp-client`（已写入）：

```yaml
- insert:
    - id: infinity-music-downloader-mcp
      name: "@deepseek-ai/dsh-mcp-client"
      config:
        serverName: infinity-music-downloader
        transport: stdio
        command: C:\Users\<你的用户名>\AppData\Local\Programs\Python\Python312\python.exe
        args:
          - <仓库路径>\desktop\mcp_server.py
        toolCallTimeoutMs: 600000
```
模板见 `dsh-cordis.patch.yml`（`id` / `serverName` 保持不变）。dsh 也可直接执行 `python imd.py ... --json`。

## Codex（OpenAI Codex CLI / App）

在项目根目录的 `.codex/config.toml` 或用户级 `~/.codex/config.toml` 合并（模板见 `codex-config.toml`）：

```toml
[mcp_servers.infinity-music-downloader]
command = "C:\\Users\\<你的用户名>\\AppData\\Local\\Programs\\Python\\Python312\\python.exe"
args = ["<仓库路径>\\desktop\\mcp_server.py"]
```

Codex 会自动读取仓库根目录 `AGENTS.md` 获取完整操作手册；命令行调用 `python imd.py ... --json` 无需任何配置。

## 其他 Agent（Claude Code / Cursor / 自研 Agent）

- 直接读取 `AGENTS.md` + `agents/HTTP_API.md`（完整 HTTP 端点与 `kind` 任务体）
- 用 `python imd.py <cmd> --json`，或 `curl` 调用 `/api/*`
- 需要 MCP 时以 stdio 方式启动 `desktop/mcp_server.py`（换行分隔 JSON-RPC 2.0，协议版本 2024-11-05，18 个工具）

## 操作示例（跨 Agent 互通验证）

Agent A 启动单曲下载：
```bash
python imd.py song-download 228908 --quality auto --json
```
Agent B 按歌词搜歌并启动专辑任务：
```bash
python imd.py lyric-search "从前从前有个人爱你很久" --json
python imd.py album-download "叶惠美" --quality mp3_128 --json
```
Agent C 查看并取消同一任务：
```bash
python imd.py jobs --json
python imd.py cancel <job_id> --json
```
网页界面同时实时显示该任务的进度（单曲/多曲/专辑任务共用同一队列）。同一时间仅允许一个任务运行；返回 `BUSY`（HTTP 409）时先等待或取消旧任务。

> 升级说明：新版 `APP_ID` 为 `infinity-music-downloader`。新版启动时若发现旧版实例，旧版空闲则先令其退出；旧版仍有任务在跑时新版拒绝启动，避免双后端并存。
