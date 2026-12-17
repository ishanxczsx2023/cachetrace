# Contributing to cachetrace

Contributions are welcome, especially anonymized real-world JSONL edge-case fixtures from Codex and Claude Code schema updates.

## Development Setup

Requirements: Python 3.12+ and Git.

~~~bash
git clone https://github.com/ishanxczsx2023/cachetrace.git
cd cachetrace
python3 -m pip install -e ".[dev]"
~~~

## Quality Gates

Every pull request must pass all checks locally and in GitHub Actions (Linux, macOS, Windows on Python 3.12 and 3.13):

~~~bash
ruff check src tests
ruff format --check src tests
mypy src
pytest --cov=cachetrace --cov-report=term-missing --cov-fail-under=85
~~~

## Design Constraints

- **Zero runtime dependencies:** `src/cachetrace/` must use only the Python 3.12+ standard library.
- **Offline deterministic tests:** All tests must pass without network access or API keys.
- **Anonymized fixtures only:** Strip all file contents, prompts, hostnames, emails, and credentials before adding JSONL fixtures under `tests/fixtures/`.

## Pull Request Policy

- Keep PRs focused on a single parser fix, attribution rule, or CLI improvement.
- If you use AI coding tools to draft changes, you remain responsible for reading every line, verifying edge cases, and running the full test suite before opening a PR.
