"""Cross-harness transcript detection, discovery, and streaming parsers."""

from __future__ import annotations

import json
from pathlib import Path

from cachetrace.models import Harness
from cachetrace.parsers._common import ParseResult, as_dict, as_str
from cachetrace.parsers.claude import parse_claude_transcript
from cachetrace.parsers.codex import parse_codex_transcript

_CODEX_TYPES = frozenset({"session_meta", "turn_context", "event_msg", "response_item"})
_CLAUDE_TYPES = frozenset({"assistant", "user", "system", "summary"})


def detect_harness(path: Path, *, max_probe_lines: int = 25) -> Harness:
    """Identify whether a JSONL file is an OpenAI Codex or Claude Code transcript."""
    probed = 0
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                loaded = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if not isinstance(loaded, dict):
                continue
            probed += 1
            record = as_dict(loaded)
            rec_type = as_str(record.get("type")).lower()
            payload = as_dict(record.get("payload"))
            message = as_dict(record.get("message"))

            if (
                rec_type in _CODEX_TYPES
                or "total_token_usage" in as_dict(payload.get("info"))
                or "cached_input_tokens" in as_dict(record.get("usage"))
            ):
                return Harness.OPENAI_CODEX

            if (
                "sessionId" in record
                or rec_type in _CLAUDE_TYPES
                or "cache_read_input_tokens" in as_dict(message.get("usage"))
            ):
                return Harness.CLAUDE_CODE

            if probed >= max_probe_lines:
                break

    if path.name.startswith("rollout-"):
        return Harness.OPENAI_CODEX
    return Harness.UNKNOWN


def parse_transcript(path: Path, harness: Harness | None = None) -> ParseResult:
    """Parse a JSONL transcript using explicit or auto-detected harness format."""
    resolved = harness if harness is not None else detect_harness(path)
    if resolved == Harness.OPENAI_CODEX:
        return parse_codex_transcript(path)
    if resolved == Harness.CLAUDE_CODE:
        return parse_claude_transcript(path)
    return ParseResult(
        file_path=str(path),
        harness=Harness.UNKNOWN,
        session_id=path.stem,
        turns=(),
    )


def discover_transcripts(root: Path) -> list[Path]:
    """Return sorted .jsonl transcript paths from a single file or directory tree."""
    if root.is_file():
        return [root] if root.suffix.lower() == ".jsonl" else []
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.jsonl") if p.is_file())


__all__ = [
    "ParseResult",
    "detect_harness",
    "discover_transcripts",
    "parse_claude_transcript",
    "parse_codex_transcript",
    "parse_transcript",
]
