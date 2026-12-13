"""Structured JSONL audit log with secret redaction and email masking."""
import json
import re
import threading
from datetime import datetime, timezone
from typing import Any

from . import config

_lock = threading.Lock()

SECRET_KEY_RE = re.compile(r"(api[_-]?key|secret|password|authorization|bearer|access[_-]?token)", re.I)
SECRET_VALUE_RES = [
    re.compile(r"nvapi-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{8,}", re.I),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
]
EMAIL_RE = re.compile(r"\b([A-Za-z0-9])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def redact_text(text: str) -> str:
    for rx in SECRET_VALUE_RES:
        text = rx.sub("[REDACTED]", text)
    if config.LLM_API_KEY:
        text = text.replace(config.LLM_API_KEY, "[REDACTED]")
    if config.WEBHOOK_SECRET:
        text = text.replace(config.WEBHOOK_SECRET, "[REDACTED]")
    return EMAIL_RE.sub(r"\1***\2", text)


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if SECRET_KEY_RE.search(str(k)) else redact(v)) for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def log(run_id: str, event_id: str | None, node: str, level: str, message: str, **data: Any) -> dict:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "run_id": run_id,
        "event_id": event_id,
        "node": node,
        "level": level,
        "message": message,
        "data": data or {},
    }
    entry = redact(entry)
    config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, open(config.LOG_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_logs(limit: int = 200, run_id: str | None = None) -> list[dict]:
    if not config.LOG_FILE.exists():
        return []
    with open(config.LOG_FILE, encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]
    if run_id:
        rows = [r for r in rows if r.get("run_id") == run_id]
    return rows[-limit:]
