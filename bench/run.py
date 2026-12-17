"""Reproducible offline throughput and memory benchmark for cachetrace."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from cachetrace.analyzer import analyze_transcript  # noqa: E402
from cachetrace.models import Harness  # noqa: E402


def _generate_synthetic_codex_log(path: Path, target_bytes: int) -> int:
    """Write a realistic Codex rollout JSONL file reaching at least target_bytes."""
    written = 0
    turns = 0
    cum_in = 0
    cum_cached = 0
    cum_out = 0
    padding = "x" * 240

    with path.open("w", encoding="utf-8") as handle:
        meta = json.dumps(
            {
                "type": "session_meta",
                "timestamp": "2026-12-12T00:00:00Z",
                "payload": {"id": "bench-codex-01", "model": "gpt-6.3-astra"},
            }
        )
        handle.write(meta + "\n")
        written += len(meta) + 1

        while written < target_bytes:
            turns += 1
            is_bust = turns % 50 == 0
            cum_in += 32_000
            if not is_bust:
                cum_cached += 30_000
            cum_out += 350
            if is_bust:
                warn = json.dumps(
                    {
                        "type": "event_msg",
                        "timestamp": "2026-12-12T00:05:00Z",
                        "payload": {
                            "type": "warning",
                            "message": "CACHE_REGRESSION: synthetic benchmark bust",
                            "pad": padding,
                        },
                    }
                )
                handle.write(warn + "\n")
                written += len(warn) + 1
            row = json.dumps(
                {
                    "type": "event_msg",
                    "timestamp": "2026-12-12T00:05:05Z",
                    "payload": {
                        "type": "token_count",
                        "note": padding,
                        "info": {
                            "total_token_usage": {
                                "input_tokens": cum_in,
                                "cached_input_tokens": cum_cached,
                                "output_tokens": cum_out,
                            }
                        },
                    },
                }
            )
            handle.write(row + "\n")
            written += len(row) + 1
    return turns


def run_benchmark(size_mb: float) -> dict[str, float | int]:
    """Generate a synthetic transcript of size_mb and benchmark parse + analyze."""
    target_bytes = int(size_mb * 1024 * 1024)
    with tempfile.TemporaryDirectory(prefix="cachetrace-bench-") as tmp_dir:
        log_path = Path(tmp_dir) / "rollout-bench.jsonl"
        expected_turns = _generate_synthetic_codex_log(log_path, target_bytes)
        actual_bytes = log_path.stat().st_size
        actual_mb = actual_bytes / (1024 * 1024)

        tracemalloc.start()
        t0 = time.perf_counter()
        report = analyze_transcript(log_path, harness=Harness.OPENAI_CODEX)
        elapsed_sec = max(1e-6, time.perf_counter() - t0)
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

    preventable = sum(1 for ev in report.events if ev.preventable)
    return {
        "actual_mb": actual_mb,
        "turns": report.turn_count,
        "expected_turns": expected_turns,
        "preventable_busts": preventable,
        "elapsed_sec": elapsed_sec,
        "throughput_mb_s": actual_mb / elapsed_sec,
        "turns_per_sec": report.turn_count / elapsed_sec,
        "peak_mem_mb": peak_bytes / (1024 * 1024),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark cachetrace streaming performance.")
    parser.add_argument(
        "--size-mb",
        type=float,
        default=100.0,
        help="Synthetic JSONL input size in MiB (default: 100.0).",
    )
    args = parser.parse_args()
    stats = run_benchmark(args.size_mb)
    print(f"Input size:        {stats['actual_mb']:.2f} MiB")
    print(f"Parsed turns:      {stats['turns']:,}")
    print(f"Preventable busts: {stats['preventable_busts']:,}")
    print(f"Elapsed time:      {stats['elapsed_sec']:.3f} s")
    print(f"Throughput:        {stats['throughput_mb_s']:.2f} MiB/s")
    print(f"Turns/sec:         {stats['turns_per_sec']:,.0f}")
    print(f"Peak Python heap:  {stats['peak_mem_mb']:.2f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
