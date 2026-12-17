"""Deterministic unit tests for core data models and prompt-cache cost math."""

from __future__ import annotations

import pytest

from cachetrace import (
    BustCause,
    CacheEvent,
    Harness,
    SessionReport,
    Severity,
    TokenUsage,
    __version__,
)
from cachetrace.pricing import (
    DEFAULT_RATES,
    estimate_bust_waste_usd,
    estimate_turn_cost_usd,
    resolve_rates,
)


def test_version_and_token_usage_ratios() -> None:
    assert __version__ == "0.1.0"
    usage = TokenUsage(
        input_tokens=1_000,
        cache_creation_tokens=1_000,
        cache_read_tokens=8_000,
        output_tokens=500,
    )
    assert usage.total_prompt_tokens == 10_000
    assert usage.cache_hit_ratio == pytest.approx(0.8)


def test_token_usage_zero_and_negative_guards() -> None:
    empty = TokenUsage()
    assert empty.total_prompt_tokens == 0
    assert empty.cache_hit_ratio == 0.0
    with pytest.raises(ValueError, match="non-negative"):
        TokenUsage(cache_read_tokens=-1)


def test_resolve_rates_exact_prefix_and_unknown() -> None:
    codex, codex_known = resolve_rates("gpt-6.3-astra-preview")
    assert codex_known is True
    assert codex.input_per_m == pytest.approx(2.50)
    assert codex.cache_read_per_m == pytest.approx(0.25)

    opus, known = resolve_rates("claude-opus-5-5-20261030")
    assert known is True
    assert opus.input_per_m == pytest.approx(4.00)
    assert opus.cache_read_per_m == pytest.approx(0.20)

    fallback, fallback_known = resolve_rates("unknown-local-model")
    assert fallback_known is False
    assert fallback == DEFAULT_RATES

    blank, blank_known = resolve_rates("   ")
    assert blank_known is False
    assert blank == DEFAULT_RATES


def test_cache_cliff_waste_and_turn_cost() -> None:
    codex_waste = estimate_bust_waste_usd(1_000_000, "gpt-6.3-astra", is_cache_write=False)
    assert codex_waste == pytest.approx(2.25)

    uncached_waste = estimate_bust_waste_usd(1_000_000, "claude-opus-5-5", is_cache_write=False)
    assert uncached_waste == pytest.approx(3.80)

    write_waste = estimate_bust_waste_usd(1_000_000, "claude-opus-5-5", is_cache_write=True)
    assert write_waste == pytest.approx(4.80)
    assert estimate_bust_waste_usd(0, "claude-opus-5-5") == 0.0
    assert estimate_bust_waste_usd(-500, "claude-opus-5-5") == 0.0

    turn = TokenUsage(input_tokens=500_000, cache_read_tokens=500_000, output_tokens=100_000)
    assert estimate_turn_cost_usd(turn, "claude-opus-5-5") == pytest.approx(4.10)


def test_session_report_overall_ratio() -> None:
    ev = CacheEvent(
        turn_index=2,
        cause=BustCause.CODEX_CACHE_REGRESSION,
        severity=Severity.ERROR,
        preventable=True,
        rebuilt_tokens=120_000,
        estimated_waste_usd=0.27,
        summary="Unexpected prompt-cache regression after image attachment",
        remediation="Avoid injecting uncached images mid-session",
        source_line=18,
    )
    report = SessionReport(
        file_path="rollout-001.jsonl",
        harness=Harness.OPENAI_CODEX,
        session_id="sess_001",
        model="gpt-6.3-astra",
        turn_count=4,
        total_prompt_tokens=200_000,
        total_cache_read_tokens=150_000,
        total_cache_creation_tokens=50_000,
        total_preventable_waste_usd=0.27,
        events=(ev,),
    )
    assert report.overall_cache_hit_ratio == pytest.approx(0.75)

    empty_report = SessionReport(
        file_path="empty.jsonl",
        harness=Harness.UNKNOWN,
        session_id="empty",
        model="",
        turn_count=0,
        total_prompt_tokens=0,
        total_cache_read_tokens=0,
        total_cache_creation_tokens=0,
        total_preventable_waste_usd=0.0,
    )
    assert empty_report.overall_cache_hit_ratio == 0.0
