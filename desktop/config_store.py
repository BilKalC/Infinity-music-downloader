"""配置持久化基础层（纯标准库；由 server.py 复用，也可被测试直接导入）。

职责：
- 解析 config.json：**读取失败不再静默回退默认值**，而是自由函数 load_config 抛出明确错误
  （CONFIG_UNREADABLE / CONFIG_INVALID），由调用方（HTTP 层/启动）转成用户可见提示；
- 写：临时文件 + os.replace（原子）；写后读回校验（verify_after_write）；
- 非致命读取（仅用于 UI 提示）用 load_config_or_default() 并带上 load_error。
字段：out_dir / port / default_quality（auto|flac|mp3_320|mp3_128）/ assistant。
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

QUALITIES = ("auto", "flac", "mp3_320", "mp3_128")
DEFAULT_PORT = 8765


class ConfigError(RuntimeError):
    """配置读取/写入失败（含可读消息，供 HTTP 400/500 返回）。"""

    def __init__(self, message: str, code: str = "CONFIG_ERROR"):
        super().__init__(message)
        self.message = message
        self.code = code


def default_out_dir() -> str:
    for root in ("E:\\", "D:\\", "F:\\"):
        if os.path.isdir(root):
            return str(Path(root) / "Music" / "InfinityMusicDownloader")
    return str(Path.home() / "Music" / "InfinityMusicDownloader")


def normalize_quality(value: object, fallback: str = "auto") -> str:
    q = str(value or "").strip().lower()
    return q if q in QUALITIES else (fallback if fallback in QUALITIES else "auto")


def parse_port(value: object, default: int = DEFAULT_PORT) -> int:
    """port 容错：int 或数字字符串（1..65535）接受，其余回退 default。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value if 1 <= value <= 65535 else default
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return n if 1 <= n <= 65535 else default


def default_assistant() -> dict:
    return {"base_url": "", "api_key": "", "model": "", "timeout_s": 90, "max_tool_rounds": 8}


def normalize_assistant(raw: object) -> dict:
    out = default_assistant()
    if isinstance(raw, dict):
        if isinstance(raw.get("base_url"), str):
            out["base_url"] = raw["base_url"].strip()
        if isinstance(raw.get("api_key"), str):
            out["api_key"] = raw["api_key"]
        if isinstance(raw.get("model"), str):
            out["model"] = raw["model"].strip()
        for key in ("timeout_s", "max_tool_rounds"):
            val = raw.get(key)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0:
                out[key] = int(val)
    return out


def load_config(path: Path, *, strict: bool = True, default_port: int = DEFAULT_PORT) -> dict:
    """读取配置。文件不存在 → 默认配置；存在但读不了/解析失败 → strict 时抛 ConfigError。"""
    cfg: dict = {
        "out_dir": default_out_dir(),
        "port": default_port,
        "default_quality": "auto",
        "assistant": default_assistant(),
    }
    p = Path(path)
    if not p.exists():
        return cfg
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except PermissionError:
        msg = "配置文件被占用或无读取权限（请关闭占用程序后重试）"
        if strict:
            raise ConfigError(f"{msg}：{p}", "CONFIG_UNREADABLE") from None
        cfg["load_error"] = f"{msg}：{p}"
        return cfg
    except (OSError, UnicodeDecodeError) as e:
        msg = f"配置文件无法读取：{e}"
        if strict:
            raise ConfigError(msg[:300], "CONFIG_UNREADABLE") from None
        cfg["load_error"] = msg[:300]
        return cfg
    except json.JSONDecodeError as e:
        msg = f"配置文件内容已损坏（JSON 解析失败，第 {e.lineno} 行）"
        if strict:
            raise ConfigError(msg[:300], "CONFIG_INVALID") from None
        cfg["load_error"] = msg[:300]
        return cfg
    if not isinstance(raw, dict):
        msg = "配置文件内容无效（顶层必须是对象）"
        if strict:
            raise ConfigError(msg, "CONFIG_INVALID")
        cfg["load_error"] = msg
        return cfg
    try:
        if isinstance(raw.get("out_dir"), str) and raw["out_dir"].strip():
            cfg["out_dir"] = raw["out_dir"].strip()
        cfg["port"] = parse_port(raw.get("port"), default_port)
        cfg["default_quality"] = normalize_quality(raw.get("default_quality"))
        cfg["assistant"] = normalize_assistant(raw.get("assistant"))
        # 保留未知顶层键由调用方（save 时）从磁盘合并，不在这里丢
    except Exception as e:  # noqa: BLE001
        if strict:
            raise ConfigError(f"配置文件处理失败：{e}"[:300], "CONFIG_INVALID") from None
        cfg["load_error"] = str(e)[:300]
    return cfg


def merge_save(path: Path, updates: dict, *, lock: threading.Lock, default_port: int = DEFAULT_PORT) -> dict:
    """读-改-写：在锁内基于磁盘现状合并 updates（保留未知顶层键），原子落盘，写后校验。

    磁盘配置损坏时**不会**覆盖它：抛 ConfigError(CONFIG_UNREADABLE/CONFIG_INVALID)，保护用户原有文件。
    返回写入后的完整 cfg（已 normalize）。
    """
    p = Path(path)
    with lock:
        if p.exists():
            cur = load_config(p, strict=True, default_port=default_port)
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raw = {}
            except Exception as e:  # noqa: BLE001
                raise ConfigError(f"配置文件读取失败：{e}"[:300], "CONFIG_UNREADABLE") from None
        else:
            cur = load_config(p, strict=False, default_port=default_port)
            raw = {}
        for k, v in (updates or {}).items():
            if k in ("out_dir", "port", "default_quality", "assistant"):
                if k == "default_quality":
                    v = normalize_quality(v)
                elif k == "port":
                    v = parse_port(v, default_port)
                cur[k] = v
            # 未知键由调用方放在 updates 里也一并保留（如 clean 测试的 custom_key）
            raw[k] = v
        raw["out_dir"] = cur.get("out_dir") or default_out_dir()
        raw["port"] = parse_port(cur.get("port"), default_port)
        raw["default_quality"] = normalize_quality(cur.get("default_quality"))
        raw["assistant"] = normalize_assistant(cur.get("assistant"))
        tmp = str(p) + ".tmp"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise ConfigError(f"配置写入失败：{e}"[:300], "CONFIG_WRITE_FAILED") from None
        # 写后校验：读回必须包含刚写入的关键字段
        try:
            back = json.loads(p.read_text(encoding="utf-8"))
            ok = (isinstance(back, dict)
                  and back.get("out_dir") == raw["out_dir"]
                  and back.get("port") == raw["port"]
                  and normalize_quality(back.get("default_quality")) == raw["default_quality"])
            if not ok:
                raise ConfigError("配置写入后校验失败（读回内容与写入不一致）", "CONFIG_VERIFY_FAILED")
        except ConfigError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ConfigError(f"配置写入后无法读回：{e}"[:300], "CONFIG_VERIFY_FAILED") from None
        cur["out_dir"] = raw["out_dir"]
        cur["port"] = raw["port"]
        cur["default_quality"] = raw["default_quality"]
        cur["assistant"] = raw["assistant"]
        return cur


def public_config(cfg: dict) -> dict:
    """GET/POST /api/config 的对外配置：只暴露 out_dir / port / default_quality；绝不含 assistant / api_key。"""
    out = {
        "out_dir": cfg.get("out_dir", ""),
        "port": cfg.get("port", DEFAULT_PORT),
        "default_quality": normalize_quality(cfg.get("default_quality")),
    }
    if cfg.get("load_error"):
        out["load_error"] = cfg["load_error"]
    return out
