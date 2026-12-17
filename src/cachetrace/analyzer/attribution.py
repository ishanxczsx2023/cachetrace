"""Deterministic root-cause attribution for Codex and Claude Code cache busts."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cachetrace.models import (
    BustCause,
    CacheEvent,
    Harness,
    SessionReport,
    SessionTurn,
    Severity,
)
from cachetrace.parsers import ParseResult, parse_transcript
from cachetrace.pricing import estimate_bust_waste_usd


@dataclass(frozen=True, slots=True)
class AnalyzerConfig:
    """Thresholds controlling TTL classification and cache-bust sensitivity."""

    ttl_seconds: float = 300.0
    min_rebuilt_tokens: int = 1_000
    warm_hit_threshold: float = 0.50
    drop_hit_threshold: float = 0.25


def _elapsed_seconds(prev_turn: SessionTurn, cur_turn: SessionTurn) -> float | None:
    if prev_turn.timestamp is None or cur_turn.timestamp is None:
        return None
    delta = (cur_turn.timestamp - prev_turn.timestamp).total_seconds()
    return delta if delta >= 0.0 else None


def _rebuilt_tokens_and_mode(turn: SessionTurn) -> tuple[int, bool]:
    if turn.usage.cache_creation_tokens > 0:
        return turn.usage.cache_creation_tokens, True
    return turn.usage.input_tokens, False


def _has_explicit_reason(turn: SessionTurn) -> bool:
    if turn.raw_miss_reason is None:
        return False
    normalized = turn.raw_miss_reason.strip().lower()
    return bool(normalized) and normalized != "unavailable"


def _classify_non_initial_turn(
    prev_turn: SessionTurn,
    cur_turn: SessionTurn,
    config: AnalyzerConfig,
) -> tuple[BustCause, Severity, bool, str, str]:
    if cur_turn.is_compact:
        return (
            BustCause.COMPACT_BOUNDARY,
            Severity.INFO,
            False,
            "Prompt cache reset at explicit conversation compaction boundary.",
            "Expected after /compact; avoid compacting more often than needed.",
        )

    reason = (cur_turn.raw_miss_reason or "").strip().lower()

    if reason == "tools_changed":
        return (
            BustCause.TOOLS_CHANGED,
            Severity.ERROR,
            True,
            "Tool schema or MCP tool ordering mutated mid-session, busting prefix cache.",
            "Keep MCP servers and tool definitions fixed during active sessions.",
        )

    if reason == "system_changed":
        return (
            BustCause.SYSTEM_CHANGED,
            Severity.ERROR,
            True,
            "System prompt or CLAUDE.md/AGENTS.md context changed mid-session.",
            "Avoid editing instruction files or toggling modes during a warm session.",
        )

    if reason == "messages_changed":
        return (
            BustCause.MESSAGES_CHANGED,
            Severity.ERROR,
            True,
            "Earlier message history was edited or rewritten, invalidating cached prefix.",
            "Avoid rewinding or mutating prior turns unless resetting context intentionally.",
        )

    if reason == "previous_message_not_found":
        if cur_turn.is_resume:
            return (
                BustCause.RESUME_PREFIX_SHIFT,
                Severity.ERROR,
                True,
                "Session resume shifted message prefix and triggered full cache rebuild.",
                "Update CLI and avoid toggling flags/plugins when resuming with --continue.",
            )
        return (
            BustCause.PREVIOUS_MESSAGE_MISSING,
            Severity.ERROR,
            True,
            "Cached parent message reference was not found, forcing full prefix rebuild.",
            "Check for truncated transcript history or concurrent writes to the same session.",
        )

    if reason == "cache_regression":
        if cur_turn.has_image_input:
            return (
                BustCause.CODEX_CACHE_REGRESSION,
                Severity.ERROR,
                True,
                "Codex reported CACHE_REGRESSION immediately after image/media input.",
                "Batch visual inputs at session start or isolate media inspection in a sub-run.",
            )
        return (
            BustCause.CODEX_CACHE_REGRESSION,
            Severity.ERROR,
            True,
            "Codex reported an unexpected CACHE_REGRESSION on a warm session.",
            "Inspect recent tool/context mutations and check Codex rollout logs for prefix drift.",
        )

    elapsed = _elapsed_seconds(prev_turn, cur_turn)
    if elapsed is not None and elapsed > config.ttl_seconds:
        minutes = elapsed / 60.0
        return (
            BustCause.TTL_EXPIRY,
            Severity.INFO,
            False,
            f"Idle gap of {minutes:.1f}m exceeded {config.ttl_seconds / 60.0:.1f}m cache TTL.",
            "Expected idle expiry; batch follow-up prompts inside the cache TTL window.",
        )

    if cur_turn.is_resume:
        return (
            BustCause.RESUME_PREFIX_SHIFT,
            Severity.ERROR,
            True,
            "Cache missed immediately after resuming session within TTL window.",
            "Ensure identical model, tools, and workspace config when resuming sessions.",
        )

    if cur_turn.harness == Harness.OPENAI_CODEX and cur_turn.has_image_input:
        return (
            BustCause.CODEX_CACHE_REGRESSION,
            Severity.ERROR,
            True,
            "Prompt cache dropped after injecting an image block into a Codex session.",
            "Avoid mid-session image attachments on large cached contexts (codex#32613).",
        )

    return (
        BustCause.UNATTRIBUTED_MISS,
        Severity.WARNING,
        True,
        "Prompt cache dropped within TTL without an explicit harness diagnostic reason.",
        "Run `cachetrace doctor` to verify volatile build outputs are ignored.",
    )


def analyze_parse_result(
    parsed: ParseResult,
    config: AnalyzerConfig | None = None,
) -> SessionReport:
    """Classify cache-invalidation events and compute preventable waste for a session."""
    cfg = config if config is not None else AnalyzerConfig()
    events: list[CacheEvent] = []
    total_prompt = 0
    total_read = 0
    total_creation = 0
    total_waste = 0.0
    session_model = ""
    prev_turn: SessionTurn | None = None

    for turn in parsed.turns:
        if turn.model and not session_model:
            session_model = turn.model

        total_prompt += turn.usage.total_prompt_tokens
        total_read += turn.usage.cache_read_tokens
        total_creation += turn.usage.cache_creation_tokens

        rebuilt, is_cache_write = _rebuilt_tokens_and_mode(turn)

        if prev_turn is None:
            if turn.usage.cache_read_tokens == 0 and rebuilt >= cfg.min_rebuilt_tokens:
                events.append(
                    CacheEvent(
                        turn_index=turn.turn_index,
                        cause=BustCause.COLD_START,
                        severity=Severity.INFO,
                        preventable=False,
                        rebuilt_tokens=rebuilt,
                        estimated_waste_usd=0.0,
                        summary="Initial cold-start prompt cache population.",
                        remediation="Expected on turn 0; reuse session to amortize prefix cost.",
                        source_line=turn.source_line,
                    )
                )
            prev_turn = turn
            continue

        hit_ratio_dropped = (
            prev_turn.usage.cache_hit_ratio >= cfg.warm_hit_threshold
            and turn.usage.cache_hit_ratio < cfg.drop_hit_threshold
        )
        is_bust = rebuilt >= cfg.min_rebuilt_tokens and (
            turn.is_compact
            or _has_explicit_reason(turn)
            or turn.usage.cache_read_tokens == 0
            or hit_ratio_dropped
        )

        if is_bust:
            cause, severity, preventable, summary, remediation = _classify_non_initial_turn(
                prev_turn,
                turn,
                cfg,
            )
            waste = (
                estimate_bust_waste_usd(
                    rebuilt,
                    turn.model or session_model,
                    is_cache_write=is_cache_write,
                )
                if preventable
                else 0.0
            )
            total_waste += waste
            events.append(
                CacheEvent(
                    turn_index=turn.turn_index,
                    cause=cause,
                    severity=severity,
                    preventable=preventable,
                    rebuilt_tokens=rebuilt,
                    estimated_waste_usd=waste,
                    summary=summary,
                    remediation=remediation,
                    source_line=turn.source_line,
                )
            )

        prev_turn = turn

    return SessionReport(
        file_path=parsed.file_path,
        harness=parsed.harness,
        session_id=parsed.session_id,
        model=session_model,
        turn_count=len(parsed.turns),
        total_prompt_tokens=total_prompt,
        total_cache_read_tokens=total_read,
        total_cache_creation_tokens=total_creation,
        total_preventable_waste_usd=total_waste,
        events=tuple(events),
    )


def analyze_transcript(
    path: Path,
    harness: Harness | None = None,
    config: AnalyzerConfig | None = None,
) -> SessionReport:
    """Parse and analyze a single local JSONL transcript file."""
    parsed = parse_transcript(path, harness=harness)
    return analyze_parse_result(parsed, config=config)
