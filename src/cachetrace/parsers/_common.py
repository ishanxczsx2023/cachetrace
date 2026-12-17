"""Shared zero-dependency helpers for streaming JSONL transcript parsers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from cachetrace.models import Harness, SessionTurn


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Structured output returned by any transcript parser."""

    file_path: str
    harness: Harness
    session_id: str
    turns: tuple[SessionTurn, ...]
    malformed_lines: int = 0
    duplicate_events_skipped: int = 0


def as_dict(value: object) -> dict[str, Any]:
    """Return a string-keyed dict if value is a dict, otherwise an empty dict."""
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return {}


def as_str(value: object) -> str:
    """Return value if it is a string, otherwise an empty string."""
    return value if isinstance(value, str) else ""


def safe_nonneg_int(value: object) -> int:
    """Coerce an untrusted JSON token counter into a safe non-negative integer."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value >= 0 else 0
    return 0


def parse_iso_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp string (including trailing Z) or return None."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None
