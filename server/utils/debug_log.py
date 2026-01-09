"""
NDJSON debug logger for Cursor DEBUG MODE.

Writes one JSON object per line to:
  /home/capsioadmin/.kanpon/ai/wechat-agent-demo5/.cursor/debug.log

Keep payloads free of secrets/PII.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Optional


_DEBUG_LOG_PATH = Path("/home/capsioadmin/.kanpon/ai/wechat-agent-demo5/.cursor/debug.log")


def dbglog(
    *,
    hypothesisId: str,
    location: str,
    message: str,
    data: Optional[Dict[str, Any]] = None,
    sessionId: str = "debug-session",
    runId: str = "post-fix",
) -> None:
    payload = {
        "timestamp": int(time.time() * 1000),
        "sessionId": sessionId,
        "runId": runId,
        "hypothesisId": hypothesisId,
        "location": location,
        "message": message,
        "data": data or {},
    }
    try:
        _DEBUG_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _DEBUG_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        # Never break runtime behavior due to debug logging.
        pass


