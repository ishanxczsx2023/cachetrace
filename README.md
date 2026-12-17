# cachetrace

[![CI](https://github.com/ishanxczsx2023/cachetrace/actions/workflows/ci.yml/badge.svg)](https://github.com/ishanxczsx2023/cachetrace/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/cachetrace.svg)](https://pypi.org/project/cachetrace/)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/ishanxczsx2023/cachetrace/blob/main/LICENSE)

Offline, zero-dependency Python 3.12+ CLI that parses local OpenAI Codex (`~/.codex/sessions`) and Claude Code (`~/.claude/projects`) JSONL transcripts to pinpoint which turns invalidated your prompt cache, why it happened, and how much quota was burned.

![cachetrace terminal output](https://raw.githubusercontent.com/ishanxczsx2023/cachetrace/main/docs/demo.svg)

## Why cachetrace

Long coding-agent sessions rely on prefix prompt caching (often a 10x to 20x discount compared to uncached input or cache writes). Existing usage trackers sum total tokens across sessions, but they do not attribute per-turn cache regressions such as:

- OpenAI Codex `CACHE_REGRESSION` drops after mid-session image attachments (e.g., `openai/codex#32613`)
- Claude Code prefix busts from `tools_changed`, `system_changed`, `messages_changed`, or `--continue` resume shifts
- Volatile workspace directories (`dist/`, `coverage/`, `graphify-out/`, `.pytest_cache/`) missing from `.claudeignore`

`cachetrace` inspects transcripts read-only with zero network calls and zero third-party runtime dependencies.

## 30-Second Quickstart

Run directly without API keys or external services:

~~~bash
# Install from PyPI (or run directly with uvx):
pip install cachetrace
# Or run zero-install:
uvx cachetrace scan

# Scan default local ~/.codex/sessions and ~/.claude/projects transcripts:
cachetrace scan

# Test offline immediately against the 12 anonymized golden fixtures:
cachetrace scan tests/fixtures

# Inspect a single transcript turn-by-turn:
cachetrace explain tests/fixtures/codex_cache_regression_image.jsonl

# Audit workspace .claudeignore hygiene and preview a unified diff patch:
cachetrace doctor . --patch
~~~

## CLI Commands and Output Formats

| Command | Purpose | Key Flags |
|---|---|---|
| `cachetrace scan [paths...]` | Audit one or more JSONL files or directories | `--harness auto\|codex\|claude`, `--ttl-seconds 300`, `--format text\|json\|sarif`, `--fail-on-waste`, `--no-color` |
| `cachetrace explain <file>` | Detailed turn-by-turn root cause and remediation | `--harness`, `--ttl-seconds`, `--min-tokens`, `--format text\|json\|sarif` |
| `cachetrace doctor [dir]` | Detect unignored volatile build/cache paths | `--ignore-file .claudeignore`, `--patch`, `--fix`, `--fail-on-issues`, `--format text\|json` |

## Classified Bust Causes

| Cause | Preventable | Description |
|---|---|---|
| `cold_start` | No | Initial cache population on turn 0 |
| `ttl_expiry` | No | Idle gap exceeded configured `--ttl-seconds` (default 300s) |
| `compact_boundary` | No | Explicit conversation compaction boundary (`/compact`) |
| `codex_cache_regression` | Yes | Codex `CACHE_REGRESSION` diagnostic or mid-session image drop |
| `tools_changed` | Yes | Tool schema or MCP server list mutated mid-session |
| `system_changed` | Yes | System prompt or `CLAUDE.md`/`AGENTS.md` mutated mid-session |
| `messages_changed` | Yes | Prior message history edited or rewritten |
| `resume_prefix_shift` | Yes | Cache rebuilt immediately after resuming a session within TTL |
| `previous_message_missing` | Yes | Parent message reference missing from cache |
| `unattributed_miss` | Yes | Hit ratio dropped within TTL without an explicit diagnostic reason |

## Benchmark

Reproduce locally on a synthetic Codex rollout JSONL stream:

~~~bash
python3 bench/run.py --size-mb 5
# Or full 100 MiB stress test:
python3 bench/run.py --size-mb 100
~~~

Measured reference run (Android Termux aarch64, Python 3.14, single core, stdlib only):

| Input Size | Parsed Turns | Preventable Busts | Elapsed | Throughput | Peak Python Heap |
|---|---:|---:|---:|---:|---:|
| 5.00 MiB | 11,060 | 221 | 2.595 s | 1.93 MiB/s (4,262 turns/s) | 4.89 MiB |

## Privacy and Security Guarantee

- **Read-only transcript parsing:** `cachetrace scan` and `explain` never modify your session logs.
- **Zero network egress:** No HTTP requests, telemetry, or external API calls exist anywhere in the codebase.
- **No credential access:** Never reads API keys, cookies, OAuth tokens, or environment secrets.
- Only `cachetrace doctor --fix` writes to disk, and strictly to the target ignore file (default `.claudeignore`).

## Limitations and Non-Goals

- **Offline log scope only:** `cachetrace` does not proxy live API traffic or intercept requests.
- **Opaque harness diagnostics:** When a harness omits `cache_miss_reason` or emits bare `unavailable` diagnostics, `cachetrace` reports `unattributed_miss` rather than guessing an unverified root cause.
- **Cost estimates, not invoices:** USD waste estimates are computed from published reference list rates in `src/cachetrace/pricing.py` and do not replace provider billing statements.
- **Top-level workspace doctor:** `cachetrace doctor` currently audits top-level volatile directories and file globs to stay fast on large monorepos.

## AI-Assisted Development Policy

This repository is architected and maintained by a human maintainer. Automated coding tools may assist with drafting, refactoring, or fixture generation, but every diff undergoes manual line-by-line review and must pass the full cross-OS CI matrix (`ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` with an 85%+ coverage gate across Linux, macOS, and Windows) before merge.

## License

MIT License — see [LICENSE](https://github.com/ishanxczsx2023/cachetrace/blob/main/LICENSE).
