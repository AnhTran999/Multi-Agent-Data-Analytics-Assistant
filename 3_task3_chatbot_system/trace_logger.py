"""Unified Observability: Local Structured JSONL Trace Logger + Langfuse Self-hosted Bridge.

Every request (Daily Report, Sub-agent 1, Sub-agent 2, Host A2A) is recorded cleanly in
`3_task3_chatbot_system/logs/agent_traces.jsonl` (immediately viewable in Tab 3 of the Web UI),
and automatically mirrored to Langfuse Self-hosted (`http://localhost:3000`) when `LANGFUSE_ENABLED=true`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

LOGS_DIR = Path(__file__).resolve().parent / "logs"
TRACE_FILE = LOGS_DIR / "agent_traces.jsonl"

_LANGFUSE_CLIENT: Any = None
_LANGFUSE_INITIALIZED = False


def _get_langfuse_client() -> Any:
    global _LANGFUSE_CLIENT, _LANGFUSE_INITIALIZED
    if _LANGFUSE_INITIALIZED:
        return _LANGFUSE_CLIENT
    _LANGFUSE_INITIALIZED = True

    enabled = os.getenv("LANGFUSE_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    pk = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    sk = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    host = os.getenv("LANGFUSE_HOST", "http://localhost:3000").strip()
    if not (enabled and pk and sk):
        return None
    try:
        from langfuse import Langfuse  # type: ignore

        _LANGFUSE_CLIENT = Langfuse(public_key=pk, secret_key=sk, host=host)
    except Exception:
        _LANGFUSE_CLIENT = None
    return _LANGFUSE_CLIENT


def log_agent_trace(
    *,
    trace_type: str,
    service_id: str,
    user_id: str = "system",
    context_id: str = "",
    task_id: str = "",
    route_branch: str = "",
    a2a_state: str = "completed",
    question: str = "",
    answer_preview: str = "",
    executed_sql: str = "",
    tool_trace: Optional[list[dict[str, Any]]] = None,
    fact_check_passed: bool = True,
    retry_count: int = 0,
    fallback_used: bool = False,
    latency_ms: float = 0.0,
    metadata: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Append a structured trace entry to local JSONL and mirror to Langfuse if active."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "trace_type": trace_type,
        "service_id": service_id,
        "user_id": user_id,
        "context_id": context_id,
        "task_id": task_id,
        "route_branch": route_branch,
        "a2a_state": a2a_state,
        "question": question,
        "answer_preview": answer_preview[:300],
        "executed_sql": executed_sql,
        "tool_trace": tool_trace or [],
        "fact_check_passed": fact_check_passed,
        "retry_count": retry_count,
        "fallback_used": fallback_used,
        "latency_ms": round(latency_ms, 1),
        "metadata": metadata or {},
    }

    with TRACE_FILE.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record, ensure_ascii=False) + "\n")

    lf = _get_langfuse_client()
    if lf is not None:
        try:
            trace = lf.trace(
                name=f"{trace_type}:{route_branch or service_id}",
                user_id=user_id,
                session_id=context_id or None,
                tags=[service_id, route_branch, a2a_state],
                input={"question": question, "service_id": service_id},
                output={"answer": answer_preview[:500], "sql": executed_sql},
                metadata={
                    "task_id": task_id,
                    "latency_ms": round(latency_ms, 1),
                    "retry_count": retry_count,
                    "fallback_used": fallback_used,
                    "tool_trace": tool_trace or [],
                },
            )
            trace.score(name="fact_check_pass", value=1.0 if fact_check_passed else 0.0)
            lf.flush()
        except Exception:
            pass

    return record


def read_recent_traces(limit: int = 50) -> list[dict[str, Any]]:
    """Read newest trace records for Tab 3 UI inspector."""
    if not TRACE_FILE.exists():
        return []
    lines = TRACE_FILE.read_text(encoding="utf-8").splitlines()
    items: list[dict[str, Any]] = []
    for ln in reversed(lines[-limit:]):
        ln = ln.strip()
        if not ln:
            continue
        try:
            items.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return items
