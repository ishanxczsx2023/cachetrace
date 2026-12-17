"""Deterministic unit tests for cache-bust attribution and .claudeignore doctor."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cachetrace.analyzer import AnalyzerConfig, analyze_parse_result, analyze_transcript
from cachetrace.linter import (
    apply_ignore_patch,
    audit_workspace_ignores,
    render_ignore_patch,
)
from cachetrace.models import BustCause, Harness, SessionTurn, Severity, TokenUsage
from cachetrace.parsers import ParseResult

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_healthy_fixtures_have_zero_preventable_waste() -> None:
    claude_rep = analyze_transcript(FIXTURES_DIR / "claude_healthy_cache.jsonl")
    assert claude_rep.turn_count == 3
    assert len(claude_rep.events) == 1
    assert claude_rep.events[0].cause == BustCause.COLD_START
    assert claude_rep.events[0].preventable is False
    assert claude_rep.total_preventable_waste_usd == 0.0
    assert claude_rep.overall_cache_hit_ratio > 0.65

    codex_rep = analyze_transcript(FIXTURES_DIR / "codex_healthy_rollout.jsonl")
    assert codex_rep.turn_count == 2
    assert len(codex_rep.events) == 1
    assert codex_rep.events[0].cause == BustCause.COLD_START
    assert codex_rep.total_preventable_waste_usd == 0.0

    dup_rep = analyze_transcript(FIXTURES_DIR / "codex_duplicate_ui_refresh.jsonl")
    assert dup_rep.turn_count == 2
    assert dup_rep.events == ()
    assert dup_rep.total_preventable_waste_usd == 0.0


@pytest.mark.parametrize(
    ("filename", "expected_cause", "expected_rebuilt"),
    [
        ("claude_tools_changed.jsonl", BustCause.TOOLS_CHANGED, 62_000),
        ("claude_system_changed.jsonl", BustCause.SYSTEM_CHANGED, 51_000),
        ("claude_messages_changed.jsonl", BustCause.MESSAGES_CHANGED, 46_000),
        ("claude_continue_resume_spike.jsonl", BustCause.RESUME_PREFIX_SHIFT, 81_000),
    ],
)
def test_claude_preventable_bust_fixtures(
    filename: str,
    expected_cause: BustCause,
    expected_rebuilt: int,
) -> None:
    report = analyze_transcript(FIXTURES_DIR / filename)
    preventable = [ev for ev in report.events if ev.preventable]
    assert len(preventable) == 1
    ev = preventable[0]
    assert ev.cause == expected_cause
    assert ev.severity == Severity.ERROR
    assert ev.rebuilt_tokens == expected_rebuilt
    assert ev.estimated_waste_usd > 0.0
    assert report.total_preventable_waste_usd == pytest.approx(ev.estimated_waste_usd)


def test_claude_ttl_and_compact_are_non_preventable() -> None:
    ttl_rep = analyze_transcript(FIXTURES_DIR / "claude_ttl_expiry.jsonl")
    assert [ev.cause for ev in ttl_rep.events] == [BustCause.COLD_START, BustCause.TTL_EXPIRY]
    assert ttl_rep.total_preventable_waste_usd == 0.0

    # With a 60-minute TTL window, an 18-minute gap becomes an unattributed miss.
    long_ttl = AnalyzerConfig(ttl_seconds=3600.0)
    unattributed_rep = analyze_transcript(FIXTURES_DIR / "claude_ttl_expiry.jsonl", config=long_ttl)
    assert unattributed_rep.events[1].cause == BustCause.UNATTRIBUTED_MISS
    assert unattributed_rep.events[1].severity == Severity.WARNING
    assert unattributed_rep.events[1].preventable is True
    assert unattributed_rep.total_preventable_waste_usd > 0.0

    compact_rep = analyze_transcript(FIXTURES_DIR / "claude_compact_boundary.jsonl")
    assert [ev.cause for ev in compact_rep.events] == [
        BustCause.COLD_START,
        BustCause.COMPACT_BOUNDARY,
    ]
    assert compact_rep.total_preventable_waste_usd == 0.0


def test_codex_cache_regression_image_fixture() -> None:
    report = analyze_transcript(FIXTURES_DIR / "codex_cache_regression_image.jsonl")
    assert len(report.events) == 1
    ev = report.events[0]
    assert ev.cause == BustCause.CODEX_CACHE_REGRESSION
    assert ev.severity == Severity.ERROR
    assert ev.preventable is True
    assert ev.rebuilt_tokens == 55_000
    assert "image" in ev.summary.lower()
    # GPT-6.3 Astra: ($2.50 - $0.25) / 1M * 55,000 = $0.12375
    assert ev.estimated_waste_usd == pytest.approx(0.12375)


def test_bare_null_and_malformed_fixtures() -> None:
    bare_rep = analyze_transcript(FIXTURES_DIR / "claude_bare_null_diagnostics.jsonl")
    assert len(bare_rep.events) == 1
    assert bare_rep.events[0].cause == BustCause.COLD_START
    assert bare_rep.events[0].rebuilt_tokens == 35_000

    mal_rep = analyze_transcript(FIXTURES_DIR / "malformed_and_truncated.jsonl")
    assert mal_rep.turn_count == 1
    assert mal_rep.events == ()


def _mk_turn(
    idx: int,
    *,
    harness: Harness = Harness.CLAUDE_CODE,
    model: str = "claude-opus-5-5",
    ts: datetime | None = None,
    in_tok: int = 200,
    create_tok: int = 0,
    read_tok: int = 0,
    reason: str | None = None,
    is_resume: bool = False,
    has_image: bool = False,
) -> SessionTurn:
    return SessionTurn(
        turn_index=idx,
        harness=harness,
        session_id="s-synth",
        message_id=f"m-{idx}",
        model=model,
        timestamp=ts,
        usage=TokenUsage(
            input_tokens=in_tok,
            cache_creation_tokens=create_tok,
            cache_read_tokens=read_tok,
            output_tokens=100,
        ),
        raw_miss_reason=reason,
        is_resume=is_resume,
        has_image_input=has_image,
        source_line=idx + 1,
    )


def test_synthetic_edge_causes_and_partial_hit_drop() -> None:
    t0 = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(seconds=30)
    t2 = t1 + timedelta(seconds=30)
    t3 = t2 + timedelta(seconds=30)
    t4 = t3 + timedelta(seconds=30)
    t5 = t4 + timedelta(seconds=30)

    parsed = ParseResult(
        file_path="synth.jsonl",
        harness=Harness.CLAUDE_CODE,
        session_id="s-synth",
        turns=(
            _mk_turn(0, ts=t0, in_tok=500, read_tok=50_000),
            # Partial drop: hit ratio drops from 99% to 10% without explicit reason -> unattributed
            _mk_turn(1, ts=t1, in_tok=200, create_tok=45_000, read_tok=5_000, reason="unavailable"),
            # previous_message_not_found WITHOUT resume -> PREVIOUS_MESSAGE_MISSING
            _mk_turn(2, ts=t2, create_tok=40_000, reason="previous_message_not_found"),
            # resume WITHOUT explicit miss reason -> RESUME_PREFIX_SHIFT
            _mk_turn(3, ts=t3, create_tok=42_000, is_resume=True),
            # explicit Codex CACHE_REGRESSION without image
            _mk_turn(
                4,
                harness=Harness.OPENAI_CODEX,
                model="gpt-6.3-astra",
                ts=t4,
                in_tok=30_000,
                reason="CACHE_REGRESSION",
            ),
            # implicit Codex image regression (no warning string)
            _mk_turn(
                5,
                harness=Harness.OPENAI_CODEX,
                model="gpt-6.3-astra",
                ts=t5,
                in_tok=32_000,
                has_image=True,
            ),
        ),
    )
    report = analyze_parse_result(parsed)
    causes = [ev.cause for ev in report.events]
    assert causes == [
        BustCause.UNATTRIBUTED_MISS,
        BustCause.PREVIOUS_MESSAGE_MISSING,
        BustCause.RESUME_PREFIX_SHIFT,
        BustCause.CODEX_CACHE_REGRESSION,
        BustCause.CODEX_CACHE_REGRESSION,
    ]
    assert report.total_preventable_waste_usd > 0.0


def test_negative_clock_skew_and_empty_parse_result() -> None:
    t0 = datetime(2026, 12, 12, 10, 5, 0, tzinfo=UTC)
    t_earlier = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
    parsed = ParseResult(
        file_path="skew.jsonl",
        harness=Harness.CLAUDE_CODE,
        session_id="s-skew",
        turns=(
            _mk_turn(0, ts=t0, create_tok=20_000),
            _mk_turn(1, ts=t_earlier, create_tok=20_000),
        ),
    )
    report = analyze_parse_result(parsed)
    assert report.events[1].cause == BustCause.UNATTRIBUTED_MISS

    empty = ParseResult(
        file_path="empty.jsonl",
        harness=Harness.UNKNOWN,
        session_id="empty",
        turns=(),
    )
    empty_rep = analyze_parse_result(empty)
    assert empty_rep.turn_count == 0
    assert empty_rep.events == ()


def test_doctor_detects_volatile_paths_and_applies_idempotent_patch(tmp_path: Path) -> None:
    (tmp_path / "dist").mkdir()
    (tmp_path / "coverage").mkdir()
    (tmp_path / "graphify-out").mkdir()
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / "debug.log").write_text("line\n", encoding="utf-8")
    (tmp_path / "src").mkdir()

    report = audit_workspace_ignores(tmp_path)
    assert report.ignore_file_exists is False
    patterns = {issue.path_pattern for issue in report.issues}
    assert patterns == {"dist/", "coverage/", "graphify-out/", ".pytest_cache/", "*.log"}

    patch = render_ignore_patch(report)
    assert "--- /dev/null" in patch
    assert "+++ b/.claudeignore" in patch
    assert "+graphify-out/" in patch
    assert "+*.log" in patch

    written = apply_ignore_patch(report)
    assert written == tmp_path.resolve() / ".claudeignore"
    assert written.is_file()

    # Re-running doctor after applying patch must yield zero issues.
    clean_report = audit_workspace_ignores(tmp_path)
    assert clean_report.ignore_file_exists is True
    assert clean_report.issues == ()
    assert render_ignore_patch(clean_report) == ""


def test_doctor_respects_existing_rules_globs_and_negations(tmp_path: Path) -> None:
    (tmp_path / "dist").mkdir()
    (tmp_path / "build").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "app.log").write_text("log\n", encoding="utf-8")

    # Ignore build/ and **/*.log, ignore dist/ then re-include !dist/, and leave node_modules open.
    ignore_content = "# existing rules\n/build/\n**/*.log\ndist/\n!dist/"
    (tmp_path / ".claudeignore").write_text(ignore_content, encoding="utf-8")

    report = audit_workspace_ignores(tmp_path)
    assert report.ignore_file_exists is True
    patterns = {issue.path_pattern for issue in report.issues}
    assert patterns == {"dist/", "node_modules/"}

    patch = render_ignore_patch(report)
    assert "--- a/.claudeignore" in patch
    assert "+node_modules/" in patch

    apply_ignore_patch(report)
    assert audit_workspace_ignores(tmp_path).issues == ()


def test_doctor_missing_directory_and_clean_apply(tmp_path: Path) -> None:
    missing_dir = tmp_path / "nonexistent"
    rep = audit_workspace_ignores(missing_dir)
    assert rep.issues == ()
    assert render_ignore_patch(rep) == ""
    apply_ignore_patch(rep)
    assert not (missing_dir / ".claudeignore").exists()
