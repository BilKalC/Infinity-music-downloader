#!/usr/bin/env python3
"""Infinity Music Downloader - 跨 Agent 统一命令行入口。

任何 Agent（WorkBuddy / Codex / dsh / Claude Code）都可调用：
    python imd.py ping
    python imd.py song-search "晴天" --json
    python imd.py song-download "<rid>" --wait --json
    python imd.py lyric-search "从前从前有个人爱你很久" --json
    python imd.py album-search "叶惠美" --json
    python imd.py album-download "<album_id>" --wait --json
    python imd.py jobs --json
    python imd.py guide --json
    python imd.py playlists --json
    python imd.py playlist-download "<id>" --wait --json

实际业务由 desktop/kwdl.py 执行，经由唯一本地 HTTP 服务共享任务队列与配置。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENTRY = ROOT / "desktop" / "kwdl.py"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__.strip())
        print("\n子命令由 desktop/kwdl.py 提供，运行 `python imd.py help` 或 `python imd.py guide --json` 查看。")
        return 0
    if args[0] == "help":
        args = ["--help"]
    return subprocess.call([sys.executable, str(ENTRY), *args], cwd=str(ROOT / "desktop"))


if __name__ == "__main__":
    sys.exit(main())
