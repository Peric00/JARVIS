"""Optional Live diagnostics with no conversation or credential logging."""

from datetime import datetime, timezone
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit


TRACE_FILE = Path(__file__).resolve().parent.parent / "local" / "launcher" / "live-trace.jsonl"
tool_context = ContextVar("live_tool_context", default={})
MAX_TRACE_BYTES = 5_000_000


def trace(event, **fields):
    if os.getenv("JARVIS_LIVE_TRACE") != "1":
        return
    record = {"time": datetime.now(timezone.utc).isoformat(), "event": event, **tool_context.get(), **fields}
    try:
        TRACE_FILE.parent.mkdir(parents=True, exist_ok=True)
        if TRACE_FILE.exists() and TRACE_FILE.stat().st_size > MAX_TRACE_BYTES:
            # Keep one older file so the log never grows without limit.
            TRACE_FILE.replace(TRACE_FILE.with_suffix(".jsonl.1"))
        with TRACE_FILE.open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def query_id(query):
    if not isinstance(query, str):
        return None
    return hashlib.sha256(query.strip().encode("utf-8")).hexdigest()[:12]


def source_metadata(result):
    return [
        (source.get("källdomän") or urlsplit(source["url"]).hostname, source.get("publicerad"), source.get("typ"))
        for source in result.get("kallor", [])
    ]
