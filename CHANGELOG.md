# Changelog

All notable changes to `cachetrace` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-17

### Added

- Normalized cross-harness transcript data contracts (`Harness`, `BustCause`, `Severity`, `TokenUsage`, `SessionTurn`, `CacheEvent`, `IgnoreIssue`, `SessionReport`) and model pricing catalog (`pricing.py`).
- Streaming, read-only JSONL parsers for OpenAI Codex (`~/.codex/sessions/**/rollout-*.jsonl` cumulative counter differencing, duplicate UI-refresh filtering, and `CACHE_REGRESSION` extraction) and Claude Code (`~/.claude/projects/**/*.jsonl` `msg_id` deduplication and null-token diagnostic handling).
- Deterministic prompt-cache attribution engine distinguishing expected events (`cold_start`, `ttl_expiry`, `compact_boundary`) from preventable regressions (`codex_cache_regression`, `tools_changed`, `system_changed`, `messages_changed`, `resume_prefix_shift`, `previous_message_missing`, `unattributed_miss`).
- Workspace `.claudeignore` hygiene auditor (`cachetrace doctor`) with unified diff generation (`--patch`) and idempotent application (`--fix`).
- Zero-dependency CLI (`cachetrace scan`, `explain`, `doctor`, `--version`) supporting ASCII tables (`--no-color` / `NO_COLOR`), JSON, and SARIF 2.1.0 output.
- 12 anonymized golden JSONL fixtures, 70 deterministic unit tests (>97% coverage), reproducible streaming benchmark (`bench/run.py`), and cross-OS GitHub Actions CI + OIDC PyPI release workflow.
