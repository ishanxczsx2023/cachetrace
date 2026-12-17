"""Detect unignored volatile workspace directories that cause context churn."""

from __future__ import annotations

import difflib
import fnmatch
from dataclasses import dataclass
from pathlib import Path

from cachetrace.models import IgnoreIssue, Severity

# Volatile directories commonly rewritten by builds, tests, and code-graph tools.
VOLATILE_DIRS: tuple[tuple[str, Severity, str], ...] = (
    ("node_modules", Severity.ERROR, "Massive dependency tree inflates file scans and context."),
    ("dist", Severity.ERROR, "Build artifacts change on every compile and bust cached file reads."),
    ("build", Severity.ERROR, "Compiled build output churns continuously during development."),
    ("target", Severity.ERROR, "Rust/JVM build outputs generate thousands of volatile files."),
    (".next", Severity.ERROR, "Next.js build cache mutates on every dev-server reload."),
    (".turbo", Severity.WARNING, "Turborepo local cache churns across task invocations."),
    ("coverage", Severity.WARNING, "Test coverage reports rewrite on every test run."),
    ("htmlcov", Severity.WARNING, "HTML coverage output rewrites on every test run."),
    ("graphify-out", Severity.ERROR, "Graph index outputs mutate frequently (graphify#1387)."),
    (".pytest_cache", Severity.WARNING, "Pytest cache mutates on every test invocation."),
    (".mypy_cache", Severity.WARNING, "Mypy incremental cache mutates on every type-check."),
    (".ruff_cache", Severity.WARNING, "Ruff lint cache mutates on every lint run."),
    ("__pycache__", Severity.WARNING, "Python bytecode files rewrite on module execution."),
    (".venv", Severity.ERROR, "Virtualenv site-packages bloat workspace scans."),
    ("venv", Severity.ERROR, "Virtualenv site-packages bloat workspace scans."),
    (".cache", Severity.WARNING, "Tool cache directory churns across CLI runs."),
)

VOLATILE_FILE_GLOBS: tuple[tuple[str, Severity, str], ...] = (
    ("*.log", Severity.WARNING, "Append-only log files change continuously during sessions."),
    (".coverage", Severity.WARNING, "SQLite coverage artifact rewrites on every test run."),
)


@dataclass(frozen=True, slots=True)
class DoctorReport:
    """Result of auditing a workspace directory for ignore-file hygiene."""

    root_path: str
    ignore_file: str
    ignore_file_exists: bool
    issues: tuple[IgnoreIssue, ...] = ()


def _parse_ignore_rules(ignore_path: Path) -> list[tuple[bool, str]]:
    if not ignore_path.is_file():
        return []
    rules: list[tuple[bool, str]] = []
    for raw_line in ignore_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line[1:].strip() if negated else line
        if pattern:
            rules.append((negated, pattern))
    return rules


def _pattern_matches(pattern: str, candidate: str, *, is_dir: bool) -> bool:
    clean_pat = pattern.lstrip("/")
    dir_only = clean_pat.endswith("/")
    if dir_only and not is_dir:
        return False
    norm_pat = clean_pat.rstrip("/")
    norm_cand = candidate.rstrip("/")
    if norm_pat == norm_cand:
        return True
    if fnmatch.fnmatch(norm_cand, norm_pat):
        return True
    if norm_pat.startswith("**/") and fnmatch.fnmatch(norm_cand, norm_pat[3:]):
        return True
    return False


def _is_ignored(rules: list[tuple[bool, str]], candidate: str, *, is_dir: bool) -> bool:
    ignored = False
    for negated, pattern in rules:
        if _pattern_matches(pattern, candidate, is_dir=is_dir):
            ignored = not negated
    return ignored


def audit_workspace_ignores(
    root: Path,
    ignore_filename: str = ".claudeignore",
) -> DoctorReport:
    """Scan top-level workspace entries for volatile paths missing from .claudeignore."""
    resolved_root = root.resolve()
    ignore_path = resolved_root / ignore_filename
    rules = _parse_ignore_rules(ignore_path)
    issues: list[IgnoreIssue] = []

    if resolved_root.is_dir():
        top_entries = sorted(resolved_root.iterdir(), key=lambda p: p.name)
        dir_names = {entry.name for entry in top_entries if entry.is_dir()}
        file_names = [entry.name for entry in top_entries if entry.is_file()]

        for dirname, severity, reason in VOLATILE_DIRS:
            if dirname in dir_names and not _is_ignored(rules, dirname, is_dir=True):
                issues.append(
                    IgnoreIssue(
                        path_pattern=f"{dirname}/",
                        severity=severity,
                        reason=reason,
                        suggested_rule=f"{dirname}/",
                    )
                )

        for file_glob, severity, reason in VOLATILE_FILE_GLOBS:
            matched_files = [name for name in file_names if fnmatch.fnmatch(name, file_glob)]
            if matched_files and any(
                not _is_ignored(rules, name, is_dir=False) for name in matched_files
            ):
                issues.append(
                    IgnoreIssue(
                        path_pattern=file_glob,
                        severity=severity,
                        reason=reason,
                        suggested_rule=file_glob,
                    )
                )

    return DoctorReport(
        root_path=str(resolved_root),
        ignore_file=str(ignore_path),
        ignore_file_exists=ignore_path.is_file(),
        issues=tuple(issues),
    )


def _compute_updated_lines(report: DoctorReport) -> tuple[list[str], list[str]]:
    ignore_path = Path(report.ignore_file)
    old_lines = (
        ignore_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        if ignore_path.is_file()
        else []
    )
    if not report.issues:
        return old_lines, list(old_lines)

    new_lines = list(old_lines)
    if new_lines and not new_lines[-1].endswith("\n"):
        new_lines[-1] = new_lines[-1] + "\n"
    if new_lines and new_lines[-1].strip() != "":
        new_lines.append("\n")

    new_lines.append("# Added by cachetrace doctor (volatile paths)\n")
    for issue in report.issues:
        new_lines.append(f"{issue.suggested_rule}\n")
    return old_lines, new_lines


def render_ignore_patch(report: DoctorReport) -> str:
    """Return a unified diff adding missing volatile ignore rules, or empty string."""
    if not report.issues:
        return ""
    ignore_name = Path(report.ignore_file).name
    old_lines, new_lines = _compute_updated_lines(report)
    from_label = f"a/{ignore_name}" if report.ignore_file_exists else "/dev/null"
    to_label = f"b/{ignore_name}"
    diff = difflib.unified_diff(old_lines, new_lines, fromfile=from_label, tofile=to_label)
    return "".join(diff)


def apply_ignore_patch(report: DoctorReport) -> Path:
    """Write suggested volatile ignore rules to disk and return the ignore file path."""
    ignore_path = Path(report.ignore_file)
    _, new_lines = _compute_updated_lines(report)
    if report.issues:
        ignore_path.write_text("".join(new_lines), encoding="utf-8")
    return ignore_path
