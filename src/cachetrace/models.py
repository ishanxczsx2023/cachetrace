"""Normalized data contracts for cross-harness transcript analysis."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Harness(StrEnum):
    """Supported local coding-agent transcript formats."""

    OPENAI_CODEX = "openai_codex"
    CLAUDE_CODE = "claude_code"
    UNKNOWN = "unknown"


class BustCause(StrEnum):
    """Classified root cause of a prompt-cache invalidation event."""

    COLD_START = "cold_start"
    TTL_EXPIRY = "ttl_expiry"
    COMPACT_BOUNDARY = "compact_boundary"
    CODEX_CACHE_REGRESSION = "codex_cache_regression"
    TOOLS_CHANGED = "tools_changed"
    SYSTEM_CHANGED = "system_changed"
    MESSAGES_CHANGED = "messages_changed"
    RESUME_PREFIX_SHIFT = "resume_prefix_shift"
    PREVIOUS_MESSAGE_MISSING = "previous_message_missing"
    UNATTRIBUTED_MISS = "unattributed_miss"


class Severity(StrEnum):
    """Actionability level for cache busts and ignore-file issues."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Normalized token counters for a single assistant turn."""

    input_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self) -> None:
        for field_name, value in (
            ("input_tokens", self.input_tokens),
            ("cache_creation_tokens", self.cache_creation_tokens),
            ("cache_read_tokens", self.cache_read_tokens),
            ("output_tokens", self.output_tokens),
        ):
            if value < 0:
                raise ValueError(f"{field_name} must be non-negative, got {value}")

    @property
    def total_prompt_tokens(self) -> int:
        """Total prompt-side tokens processed on this turn."""
        return self.input_tokens + self.cache_creation_tokens + self.cache_read_tokens

    @property
    def cache_hit_ratio(self) -> float:
        """Fraction of prompt tokens served from cache in [0.0, 1.0]."""
        total = self.total_prompt_tokens
        if total == 0:
            return 0.0
        return self.cache_read_tokens / total


@dataclass(frozen=True, slots=True)
class SessionTurn:
    """One deduplicated model turn parsed from a local JSONL transcript."""

    turn_index: int
    harness: Harness
    session_id: str
    message_id: str
    model: str
    timestamp: datetime | None
    usage: TokenUsage
    raw_miss_reason: str | None = None
    is_resume: bool = False
    is_compact: bool = False
    has_image_input: bool = False
    source_line: int = 0


@dataclass(frozen=True, slots=True)
class CacheEvent:
    """A single diagnosed cache invalidation or cold-start event."""

    turn_index: int
    cause: BustCause
    severity: Severity
    preventable: bool
    rebuilt_tokens: int
    estimated_waste_usd: float
    summary: str
    remediation: str
    source_line: int = 0


@dataclass(frozen=True, slots=True)
class IgnoreIssue:
    """A volatile workspace path missing from .claudeignore or equivalent."""

    path_pattern: str
    severity: Severity
    reason: str
    suggested_rule: str


@dataclass(frozen=True, slots=True)
class SessionReport:
    """Aggregated diagnostic output for one analyzed transcript file."""

    file_path: str
    harness: Harness
    session_id: str
    model: str
    turn_count: int
    total_prompt_tokens: int
    total_cache_read_tokens: int
    total_cache_creation_tokens: int
    total_preventable_waste_usd: float
    events: tuple[CacheEvent, ...] = ()

    @property
    def overall_cache_hit_ratio(self) -> float:
        """Overall cache hit ratio across all turns in the session."""
        if self.total_prompt_tokens == 0:
            return 0.0
        return self.total_cache_read_tokens / self.total_prompt_tokens
