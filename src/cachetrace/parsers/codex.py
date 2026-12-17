"""Streaming read-only parser for local OpenAI Codex (~/.codex) rollout JSONL logs."""

from __future__ import annotations

import json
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


def _extract_codex_counters(raw: dict[str, Any]) -> tuple[int, int, int]:
    total_in = safe_nonneg_int(raw.get("input_tokens"))
    cached_in = safe_nonneg_int(raw.get("cached_input_tokens"))
    out_tok = safe_nonneg_int(raw.get("output_tokens"))
    return total_in, cached_in, out_tok


def _to_token_usage(delta_in: int, delta_cached: int, delta_out: int) -> TokenUsage:
    cached = min(delta_cached, delta_in)
    uncached = max(0, delta_in - cached)
    return TokenUsage(
        input_tokens=uncached,
        cache_creation_tokens=0,
        cache_read_tokens=cached,
        output_tokens=delta_out,
    )


def _payload_has_image(payload: dict[str, Any]) -> bool:
    content = payload.get("content")
    if not isinstance(content, list):
        return False
    for block in content:
        item = as_dict(block)
        if as_str(item.get("type")) in ("input_image", "image"):
            return True
    return False


def parse_codex_transcript(path: Path) -> ParseResult:
    """Stream-parse a Codex rollout JSONL file, differencing cumulative token counts."""
    session_id = path.stem
    current_model = ""
    turns: list[SessionTurn] = []
    prev_totals: tuple[int, int, int] | None = None
    malformed_lines = 0
    duplicate_events_skipped = 0
    next_is_resume = False
    next_is_compact = False
    next_has_image = False
    pending_miss_reason: str | None = None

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
            rec_type = as_str(record.get("type")).lower()
            payload = as_dict(record.get("payload"))

            if rec_type == "session_meta":
                meta_id = as_str(payload.get("id"))
                if meta_id:
                    session_id = meta_id
                meta_model = as_str(payload.get("model"))
                if meta_model:
                    current_model = meta_model
                continue

            if rec_type == "turn_context":
                ctx_model = as_str(payload.get("model"))
                if ctx_model:
                    current_model = ctx_model
                if bool(payload.get("resumed")):
                    next_is_resume = True
                continue

            if rec_type == "response_item":
                if _payload_has_image(payload):
                    next_has_image = True
                continue

            if rec_type != "event_msg" and rec_type != "token_count":
                continue

            ev = payload if rec_type == "event_msg" else record
            ev_type = as_str(ev.get("type")).lower()

            if ev_type in ("context_compacted", "compacted"):
                next_is_compact = True
                continue
            if ev_type in ("session_resumed", "resumed"):
                next_is_resume = True
                continue
            if ev_type in ("cache_regression", "warning", "diagnostic"):
                msg = as_str(ev.get("message")) or as_str(ev.get("reason"))
                if "cache_regression" in msg.lower() or ev_type == "cache_regression":
                    pending_miss_reason = "CACHE_REGRESSION"
                continue

            if ev_type != "token_count":
                continue

            info_raw = ev.get("info")
            if not isinstance(info_raw, dict):
                duplicate_events_skipped += 1
                continue
            info = as_dict(info_raw)
            total_usage = as_dict(info.get("total_token_usage"))
            last_usage = as_dict(info.get("last_token_usage"))

            if total_usage:
                cur_totals = _extract_codex_counters(total_usage)
                if prev_totals == cur_totals:
                    duplicate_events_skipped += 1
                    continue
                if (
                    prev_totals is not None
                    and cur_totals[0] >= prev_totals[0]
                    and cur_totals[1] >= prev_totals[1]
                    and cur_totals[2] >= prev_totals[2]
                ):
                    delta_in = cur_totals[0] - prev_totals[0]
                    delta_cached = cur_totals[1] - prev_totals[1]
                    delta_out = cur_totals[2] - prev_totals[2]
                elif last_usage:
                    delta_in, delta_cached, delta_out = _extract_codex_counters(last_usage)
                else:
                    delta_in, delta_cached, delta_out = cur_totals
                prev_totals = cur_totals
            elif last_usage:
                delta_in, delta_cached, delta_out = _extract_codex_counters(last_usage)
            else:
                duplicate_events_skipped += 1
                continue

            if delta_in == 0 and delta_cached == 0 and delta_out == 0:
                duplicate_events_skipped += 1
                continue

            ev_model = as_str(ev.get("model")) or as_str(info.get("model")) or current_model
            inline_reason = as_str(ev.get("reason")) or pending_miss_reason
            turns.append(
                SessionTurn(
                    turn_index=len(turns),
                    harness=Harness.OPENAI_CODEX,
                    session_id=session_id,
                    message_id=f"codex-line-{line_no}",
                    model=ev_model,
                    timestamp=parse_iso_timestamp(record.get("timestamp")),
                    usage=_to_token_usage(delta_in, delta_cached, delta_out),
                    raw_miss_reason=inline_reason or None,
                    is_resume=next_is_resume,
                    is_compact=next_is_compact,
                    has_image_input=next_has_image,
                    source_line=line_no,
                )
            )
            next_is_resume = False
            next_is_compact = False
            next_has_image = False
            pending_miss_reason = None

    return ParseResult(
        file_path=str(path),
        harness=Harness.OPENAI_CODEX,
        session_id=session_id,
        turns=tuple(turns),
        malformed_lines=malformed_lines,
        duplicate_events_skipped=duplicate_events_skipped,
    )
