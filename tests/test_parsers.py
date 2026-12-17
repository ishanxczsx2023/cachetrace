"""Unit tests for streaming Codex and Claude Code parsers and golden fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cachetrace.models import Harness
from cachetrace.parsers import (
    detect_harness,
    discover_transcripts,
    parse_claude_transcript,
    parse_codex_transcript,
    parse_transcript,
)
from cachetrace.parsers._common import (
    as_dict,
    as_str,
    parse_iso_timestamp,
    safe_nonneg_int,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0),
        (42, 42),
        (-10, 0),
        (True, 0),
        (False, 0),
        (None, 0),
        ("123", 0),
        (3.5, 0),
    ],
)
def test_safe_nonneg_int_edge_cases(raw: object, expected: int) -> None:
    assert safe_nonneg_int(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expect_valid"),
    [
        ("2026-12-10T10:00:00Z", True),
        ("2026-12-10T10:00:00+00:00", True),
        ("  2026-12-10T10:00:00Z  ", True),
        ("", False),
        ("   ", False),
        ("not-a-timestamp", False),
        (None, False),
        (12345, False),
    ],
)
def test_parse_iso_timestamp_variants(raw: object, expect_valid: bool) -> None:
    parsed = parse_iso_timestamp(raw)
    assert (parsed is not None) is expect_valid


def test_common_coercion_helpers() -> None:
    assert as_dict({"a": 1}) == {"a": 1}
    assert as_dict(["x"]) == {}
    assert as_dict(None) == {}
    assert as_str("hello") == "hello"
    assert as_str(42) == ""


@pytest.mark.parametrize(
    ("filename", "expected_harness"),
    [
        ("claude_healthy_cache.jsonl", Harness.CLAUDE_CODE),
        ("claude_tools_changed.jsonl", Harness.CLAUDE_CODE),
        ("claude_system_changed.jsonl", Harness.CLAUDE_CODE),
        ("claude_messages_changed.jsonl", Harness.CLAUDE_CODE),
        ("claude_continue_resume_spike.jsonl", Harness.CLAUDE_CODE),
        ("claude_ttl_expiry.jsonl", Harness.CLAUDE_CODE),
        ("claude_compact_boundary.jsonl", Harness.CLAUDE_CODE),
        ("claude_bare_null_diagnostics.jsonl", Harness.CLAUDE_CODE),
        ("codex_healthy_rollout.jsonl", Harness.OPENAI_CODEX),
        ("codex_cache_regression_image.jsonl", Harness.OPENAI_CODEX),
        ("codex_duplicate_ui_refresh.jsonl", Harness.OPENAI_CODEX),
        ("malformed_and_truncated.jsonl", Harness.CLAUDE_CODE),
    ],
)
def test_detect_harness_on_all_12_golden_fixtures(
    filename: str, expected_harness: Harness
) -> None:
    assert detect_harness(FIXTURES_DIR / filename) == expected_harness


def test_claude_healthy_cache_fixture() -> None:
    res = parse_transcript(FIXTURES_DIR / "claude_healthy_cache.jsonl")
    assert res.harness == Harness.CLAUDE_CODE
    assert res.session_id == "cl-healthy-01"
    assert len(res.turns) == 3
    assert res.malformed_lines == 0
    assert res.duplicate_events_skipped == 0
    assert res.turns[0].usage.cache_creation_tokens == 40_000
    assert res.turns[1].usage.cache_read_tokens == 40_500
    assert res.turns[2].usage.cache_hit_ratio > 0.95


@pytest.mark.parametrize(
    ("filename", "expected_reason"),
    [
        ("claude_tools_changed.jsonl", "tools_changed"),
        ("claude_system_changed.jsonl", "system_changed"),
        ("claude_messages_changed.jsonl", "messages_changed"),
        ("claude_continue_resume_spike.jsonl", "previous_message_not_found"),
    ],
)
def test_claude_diagnostic_miss_reasons(filename: str, expected_reason: str) -> None:
    res = parse_claude_transcript(FIXTURES_DIR / filename)
    assert len(res.turns) == 2
    assert res.turns[1].raw_miss_reason == expected_reason


def test_claude_resume_and_compact_flags() -> None:
    resume_res = parse_claude_transcript(FIXTURES_DIR / "claude_continue_resume_spike.jsonl")
    assert resume_res.turns[0].is_resume is False
    assert resume_res.turns[1].is_resume is True

    compact_res = parse_claude_transcript(FIXTURES_DIR / "claude_compact_boundary.jsonl")
    assert compact_res.turns[0].is_compact is False
    assert compact_res.turns[1].is_compact is True


def test_claude_ttl_expiry_timestamps() -> None:
    res = parse_claude_transcript(FIXTURES_DIR / "claude_ttl_expiry.jsonl")
    assert len(res.turns) == 2
    assert res.turns[0].timestamp is not None
    assert res.turns[1].timestamp is not None
    gap_sec = (res.turns[1].timestamp - res.turns[0].timestamp).total_seconds()
    assert gap_sec == pytest.approx(1080.0)


def test_claude_bare_null_diagnostics_and_msg_id_dedup() -> None:
    res = parse_claude_transcript(FIXTURES_DIR / "claude_bare_null_diagnostics.jsonl")
    assert len(res.turns) == 1
    assert res.duplicate_events_skipped == 1
    turn = res.turns[0]
    assert turn.message_id == "msg_b1"
    assert turn.has_image_input is True
    assert turn.raw_miss_reason == "unavailable"
    assert turn.usage.input_tokens == 600
    assert turn.usage.cache_creation_tokens == 35_000
    assert turn.usage.output_tokens == 210


def test_codex_healthy_rollout_differencing() -> None:
    res = parse_transcript(FIXTURES_DIR / "codex_healthy_rollout.jsonl")
    assert res.harness == Harness.OPENAI_CODEX
    assert res.session_id == "cx-healthy-09"
    assert len(res.turns) == 2
    assert res.turns[0].model == "gpt-6.3-astra"
    assert res.turns[0].usage.input_tokens == 30_000
    assert res.turns[0].usage.cache_read_tokens == 0
    assert res.turns[1].usage.input_tokens == 2_500
    assert res.turns[1].usage.cache_read_tokens == 29_500
    assert res.turns[1].usage.output_tokens == 500


def test_codex_cache_regression_with_image() -> None:
    res = parse_codex_transcript(FIXTURES_DIR / "codex_cache_regression_image.jsonl")
    assert len(res.turns) == 2
    assert res.turns[0].usage.cache_read_tokens == 45_000
    assert res.turns[1].has_image_input is True
    assert res.turns[1].raw_miss_reason == "CACHE_REGRESSION"
    assert res.turns[1].usage.input_tokens == 55_000
    assert res.turns[1].usage.cache_read_tokens == 0


def test_codex_duplicate_ui_refresh_and_null_info_skipped() -> None:
    res = parse_codex_transcript(FIXTURES_DIR / "codex_duplicate_ui_refresh.jsonl")
    assert len(res.turns) == 2
    assert res.duplicate_events_skipped == 3
    assert res.turns[0].usage.input_tokens == 4_000
    assert res.turns[0].usage.cache_read_tokens == 16_000
    assert res.turns[1].usage.input_tokens == 2_000
    assert res.turns[1].usage.cache_read_tokens == 19_000


def test_malformed_and_truncated_stream_resilience() -> None:
    res = parse_claude_transcript(FIXTURES_DIR / "malformed_and_truncated.jsonl")
    assert res.malformed_lines == 3
    assert len(res.turns) == 1
    assert res.turns[0].timestamp is None
    assert res.turns[0].usage.input_tokens == 0
    assert res.turns[0].usage.cache_read_tokens == 5_000


def test_codex_counter_reset_and_last_usage_fallback(tmp_path: Path) -> None:
    log_path = tmp_path / "rollout-reset.jsonl"
    rows = [
        {"type": "session_meta", "payload": {"id": "cx-reset", "model": "codex-mini"}},
        {"type": "turn_context", "payload": {"model": "codex-mini", "resumed": True}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": 50_000,
                        "cached_input_tokens": 40_000,
                        "output_tokens": 300,
                    }
                },
            },
        },
        {"type": "event_msg", "payload": {"type": "context_compacted"}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": 12_000,
                        "cached_input_tokens": 0,
                        "output_tokens": 100,
                    },
                    "last_token_usage": {
                        "input_tokens": 12_000,
                        "cached_input_tokens": 0,
                        "output_tokens": 100,
                    },
                },
            },
        },
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "last_token_usage": {
                        "input_tokens": 8_000,
                        "cached_input_tokens": 6_000,
                        "output_tokens": 80,
                    }
                },
            },
        },
        {"type": "event_msg", "payload": {"type": "token_count", "info": {}}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "last_token_usage": {
                        "input_tokens": 0,
                        "cached_input_tokens": 0,
                        "output_tokens": 0,
                    }
                },
            },
        },
        "{broken",
        "[]",
    ]
    lines = [r if isinstance(r, str) else json.dumps(r) for r in rows]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = parse_codex_transcript(log_path)
    assert res.malformed_lines == 2
    assert res.duplicate_events_skipped == 2
    assert len(res.turns) == 3
    assert res.turns[0].is_resume is True
    assert res.turns[1].is_compact is True
    assert res.turns[1].usage.input_tokens == 12_000
    assert res.turns[2].usage.cache_read_tokens == 6_000
    assert res.turns[2].usage.input_tokens == 2_000


def test_unknown_harness_empty_file_and_discovery(tmp_path: Path) -> None:
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("\n\n", encoding="utf-8")
    assert detect_harness(empty_file) == Harness.UNKNOWN
    empty_res = parse_transcript(empty_file)
    assert empty_res.harness == Harness.UNKNOWN
    assert empty_res.turns == ()

    rollout_empty = tmp_path / "rollout-empty.jsonl"
    rollout_empty.write_text('{"foo": "bar"}\n', encoding="utf-8")
    assert detect_harness(rollout_empty) == Harness.OPENAI_CODEX

    sub = tmp_path / "nested"
    sub.mkdir()
    (sub / "a.jsonl").write_text("{}\n", encoding="utf-8")
    (sub / "ignore.txt").write_text("hi\n", encoding="utf-8")

    discovered = discover_transcripts(tmp_path)
    assert len(discovered) == 3
    assert discover_transcripts(empty_file) == [empty_file]
    assert discover_transcripts(sub / "ignore.txt") == []
    assert discover_transcripts(tmp_path / "does-not-exist") == []
    assert len(discover_transcripts(FIXTURES_DIR)) == 12
