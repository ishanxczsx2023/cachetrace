"""Streaming read-only parser for local Claude Code (~/.claude) JSONL transcripts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from cachetrace.models import Harness, SessionTurn, TokenUsage
from cachetrace.parsers._common import (
    ParseResult,
    as_dict,
    as_str,
    parse_iso_timestamp,
    safe_nonneg_int,
)


@dataclass
class _PendingClaudeTurn:
    session_id: str
    message_id: str
    model: str
    timestamp: datetime | None
    input_tokens: int
    cache_creation_tokens: int
    cache_read_tokens: int
    output_tokens: int
    raw_miss_reason: str | None
    is_resume: bool
    is_compact: bool
    has_image_input: bool
    source_line: int


def _extract_miss_reason(record: dict[str, Any], message: dict[str, Any]) -> str | None:
    for container in (message, record):
        diag = as_dict(container.get("diagnostics"))
        for key in ("cache_miss_reason", "cacheMissReason"):
            reason = as_str(diag.get(key)) or as_str(container.get(key))
            if reason:
                return reason
    return None


def _message_has_image(message: dict[str, Any]) -> bool:
    content = message.get("content")
    if not isinstance(content, list):
        return False
    for block in content:
        item = as_dict(block)
        if as_str(item.get("type")) in ("image", "input_image"):
            return True
    return False


def parse_claude_transcript(path: Path) -> ParseResult:
    """Stream-parse a Claude Code JSONL file with msg_id deduplication."""
    session_id = path.stem
    pending_order: list[str] = []
    by_msg_id: dict[str, _PendingClaudeTurn] = {}
    malformed_lines = 0
    duplicate_events_skipped = 0
    next_is_resume = False
    next_is_compact = False
    next_has_image = False

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                loaded = json.loads(stripped)
            except json.JSONDecodeError:
                malformed_lines += 1
                continue
            if not isinstance(loaded, dict):
                malformed_lines += 1
                continue

            record = as_dict(loaded)
            rec_session = as_str(record.get("sessionId")) or as_str(record.get("session_id"))
            if rec_session:
                session_id = rec_session

            rec_type = as_str(record.get("type")).lower()
            subtype = as_str(record.get("subtype")).lower()
            message = as_dict(record.get("message"))

            if rec_type == "system":
                if subtype == "compact_boundary" or bool(record.get("isCompactSummary")):
                    next_is_compact = True
                if subtype == "resume" or bool(record.get("resumedFrom")):
                    next_is_resume = True
                continue

            if rec_type == "user":
                if _message_has_image(message):
                    next_has_image = True
                continue

            is_assistant = rec_type == "assistant" or as_str(message.get("role")) == "assistant"
            if not is_assistant:
                continue

            usage = as_dict(message.get("usage")) or as_dict(record.get("usage"))
            raw_miss = _extract_miss_reason(record, message)
            if not usage and raw_miss is None:
                continue

            msg_id = as_str(message.get("id")) or as_str(record.get("uuid")) or f"line-{line_no}"
            model = as_str(message.get("model")) or as_str(record.get("model"))
            ts = parse_iso_timestamp(record.get("timestamp"))
            in_tok = safe_nonneg_int(usage.get("input_tokens"))
            create_tok = safe_nonneg_int(usage.get("cache_creation_input_tokens"))
            read_tok = safe_nonneg_int(usage.get("cache_read_input_tokens"))
            out_tok = safe_nonneg_int(usage.get("output_tokens"))
            is_resume = next_is_resume or bool(record.get("isResume"))
            is_compact = next_is_compact or bool(record.get("isCompactSummary"))
            has_image = next_has_image

            if msg_id in by_msg_id:
                duplicate_events_skipped += 1
                existing = by_msg_id[msg_id]
                existing.input_tokens = max(existing.input_tokens, in_tok)
                existing.cache_creation_tokens = max(existing.cache_creation_tokens, create_tok)
                existing.cache_read_tokens = max(existing.cache_read_tokens, read_tok)
                existing.output_tokens = max(existing.output_tokens, out_tok)
                if model and not existing.model:
                    existing.model = model
                if ts is not None and existing.timestamp is None:
                    existing.timestamp = ts
                if raw_miss and (
                    existing.raw_miss_reason is None or existing.raw_miss_reason == "unavailable"
                ):
                    existing.raw_miss_reason = raw_miss
                existing.is_resume = existing.is_resume or is_resume
                existing.is_compact = existing.is_compact or is_compact
                existing.has_image_input = existing.has_image_input or has_image
            else:
                pending_order.append(msg_id)
                by_msg_id[msg_id] = _PendingClaudeTurn(
                    session_id=session_id,
                    message_id=msg_id,
                    model=model,
                    timestamp=ts,
                    input_tokens=in_tok,
                    cache_creation_tokens=create_tok,
                    cache_read_tokens=read_tok,
                    output_tokens=out_tok,
                    raw_miss_reason=raw_miss,
                    is_resume=is_resume,
                    is_compact=is_compact,
                    has_image_input=has_image,
                    source_line=line_no,
                )

            next_is_resume = False
            next_is_compact = False
            next_has_image = False

    turns = tuple(
        SessionTurn(
            turn_index=idx,
            harness=Harness.CLAUDE_CODE,
            session_id=item.session_id,
            message_id=item.message_id,
            model=item.model,
            timestamp=item.timestamp,
            usage=TokenUsage(
                input_tokens=item.input_tokens,
                cache_creation_tokens=item.cache_creation_tokens,
                cache_read_tokens=item.cache_read_tokens,
                output_tokens=item.output_tokens,
            ),
            raw_miss_reason=item.raw_miss_reason,
            is_resume=item.is_resume,
            is_compact=item.is_compact,
            has_image_input=item.has_image_input,
            source_line=item.source_line,
        )
        for idx, item in enumerate(by_msg_id[mid] for mid in pending_order)
    )
    return ParseResult(
        file_path=str(path),
        harness=Harness.CLAUDE_CODE,
        session_id=session_id,
        turns=turns,
        malformed_lines=malformed_lines,
        duplicate_events_skipped=duplicate_events_skipped,
    )
