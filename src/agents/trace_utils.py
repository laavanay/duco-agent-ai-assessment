"""Structured execution trace logging for LangGraph agentic auditability."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from src.schemas.models import TraceEvent


def append_trace(
    trace: Optional[list[dict[str, Any]]],
    node: str,
    event_type: str,
    summary: str,
    status: str = "ok",
    details: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Return a new trace list with a validated, monotonically numbered TraceEvent."""
    existing = list(trace or [])
    event = TraceEvent(
        step=len(existing) + 1,
        timestamp=datetime.now(timezone.utc).isoformat(),
        node=node,
        event_type=event_type,
        status=status,
        summary=summary,
        details=details or {},
    )
    existing.append(event.model_dump(mode="json"))
    return existing
