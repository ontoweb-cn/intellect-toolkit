"""Skill 调用日志埋点（P2.5-9 跨仓库配置）。

按 cognitive-wargame ``scripts/skill_failure_monitor.py`` 约定的 JSONL schema
记录每次 Skill 调用，供按周聚合失败率监控消费。

日志路径：``$INTELLECT_HOME/logs/skill_calls.jsonl``
每行 schema::
    {"ts": ISO8601, "skill": str, "profile": str,
     "status": "success"|"failure"|"timeout", "duration_ms": int, "error": str?}

设计约束：
    - 线程安全（threading.Lock 保护文件写入）
    - 失败静默（不阻断 Skill 调用，仅 logging.debug）
    - 追加写入（``open(..., "a")``），不读取/修改已有内容
"""
import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_lock = threading.Lock()


def _log_path():
    """返回当前 INTELLECT_HOME 下的 skill_calls.jsonl 路径。"""
    home = os.environ.get("INTELLECT_HOME", os.path.expanduser("~/.intellect"))
    log_dir = Path(home) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "skill_calls.jsonl"


def log_skill_call(
    skill_name,
    profile,
    status,
    duration_ms,
    error=None,
):
    """记录一条 Skill 调用日志（JSONL 追加写入）。

    参数:
        skill_name: Skill 名称（如 "blue-strategist"）
        profile: 当前 Profile 名称（如 "blue-team"）
        status: "success" | "failure" | "timeout"
        duration_ms: 调用耗时（毫秒）
        error: 失败时的异常类型名（如 "SkillNotFoundError"），成功时 None

    失败时仅 logging.debug，不抛异常。
    """
    entry = {
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(),
        "skill": skill_name or "unknown",
        "profile": profile or "default",
        "status": status,
        "duration_ms": int(duration_ms),
    }
    if error:
        entry["error"] = error

    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        with _lock:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        logger.debug("skill_call_logger 写入失败", exc_info=True)
