# Repository Guidelines for Coding Agents

## Architecture

`cachetrace` is a pure Python 3.12+ standard-library package (`dependencies = []` in `pyproject.toml`):

- `src/cachetrace/models.py`: Frozen dataclass contracts and `StrEnum` definitions.
- `src/cachetrace/pricing.py`: Model token rates and cache-bust USD waste math.
- `src/cachetrace/parsers/`: Streaming read-only JSONL parsers (`codex.py`, `claude.py`, `_common.py`) and harness auto-detection (`__init__.py`).
- `src/cachetrace/analyzer/attribution.py`: Deterministic root-cause classification and `SessionReport` aggregation.
- `src/cachetrace/linter/ignore_check.py`: Workspace ignore auditor and unified diff patcher.
- `src/cachetrace/formatters.py`: Terminal, JSON, and SARIF 2.1.0 renderers.
- `src/cachetrace/cli.py`: `argparse` entrypoint (`scan`, `explain`, `doctor`).
- `tests/fixtures/`: 12 anonymized golden JSONL fixtures covering Codex and Claude Code behaviors.

## Non-Negotiable Rules

1. Never add third-party runtime dependencies to `[project].dependencies`.
2. Never add network calls or write operations inside `parsers/` or `analyzer/`.
3. Maintain strict typing (`mypy src`) and >=85% test coverage across Ubuntu, macOS, and Windows.
4. Keep line length <= 100 characters (`ruff check src tests && ruff format --check src tests`).
