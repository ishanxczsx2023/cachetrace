"""Zero-dependency command-line interface for cachetrace."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from cachetrace import __version__
from cachetrace.analyzer import AnalyzerConfig, analyze_transcript
from cachetrace.formatters import (
    render_json_doctor,
    render_json_scan,
    render_sarif_scan,
    render_terminal_doctor,
    render_terminal_explain,
    render_terminal_scan,
)
from cachetrace.linter import apply_ignore_patch, audit_workspace_ignores
from cachetrace.models import Harness, SessionReport
from cachetrace.parsers import discover_transcripts

_HARNESS_MAP: dict[str, Harness | None] = {
    "auto": None,
    "codex": Harness.OPENAI_CODEX,
    "claude": Harness.CLAUDE_CODE,
}


def default_transcript_dirs(home: Path | None = None) -> list[Path]:
    """Return existing default local Codex and Claude Code transcript directories."""
    base = home if home is not None else Path.home()
    candidates = (
        base / ".codex" / "sessions",
        base / ".claude" / "projects",
    )
    return [path for path in candidates if path.is_dir()]


def _should_use_color(no_color_flag: bool, stream: TextIO) -> bool:
    return (
        not no_color_flag
        and not os.environ.get("NO_COLOR")
        and bool(getattr(stream, "isatty", lambda: False)())
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cachetrace",
        description=(
            "Offline prompt-cache invalidation debugger for OpenAI Codex and Claude Code logs."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"cachetrace {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command")

    scan_p = subparsers.add_parser(
        "scan",
        help="Scan one or more JSONL files or transcript directories.",
    )
    scan_p.add_argument(
        "paths",
        nargs="*",
        help="Files or directories to scan (defaults to ~/.codex/sessions and ~/.claude/projects).",
    )
    scan_p.add_argument(
        "--harness",
        choices=("auto", "codex", "claude"),
        default="auto",
        help="Force a parser format or auto-detect per file (default: auto).",
    )
    scan_p.add_argument(
        "--ttl-seconds",
        type=float,
        default=300.0,
        help="Expected prompt-cache TTL window in seconds (default: 300).",
    )
    scan_p.add_argument(
        "--min-tokens",
        type=int,
        default=1_000,
        help="Minimum rebuilt tokens to report a cache-bust event (default: 1000).",
    )
    scan_p.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="Output format (default: text).",
    )
    scan_p.add_argument(
        "--fail-on-waste",
        action="store_true",
        help="Exit with code 1 if any preventable cache invalidation is found.",
    )
    scan_p.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color sequences in terminal output.",
    )

    explain_p = subparsers.add_parser(
        "explain",
        help="Print a detailed turn-by-turn breakdown for a single JSONL transcript.",
    )
    explain_p.add_argument("path", help="Path to a single .jsonl transcript file.")
    explain_p.add_argument(
        "--harness",
        choices=("auto", "codex", "claude"),
        default="auto",
        help="Force a parser format or auto-detect (default: auto).",
    )
    explain_p.add_argument(
        "--ttl-seconds",
        type=float,
        default=300.0,
        help="Expected prompt-cache TTL window in seconds (default: 300).",
    )
    explain_p.add_argument(
        "--min-tokens",
        type=int,
        default=1_000,
        help="Minimum rebuilt tokens to report a cache-bust event (default: 1000).",
    )
    explain_p.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="Output format (default: text).",
    )
    explain_p.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color sequences in terminal output.",
    )

    doctor_p = subparsers.add_parser(
        "doctor",
        help="Audit workspace for unignored volatile directories that churn prompt caches.",
    )
    doctor_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Workspace directory to inspect (default: current directory).",
    )
    doctor_p.add_argument(
        "--ignore-file",
        default=".claudeignore",
        help="Ignore filename to audit/update (default: .claudeignore).",
    )
    doctor_p.add_argument(
        "--patch",
        action="store_true",
        help="Include a unified diff patch adding missing volatile rules.",
    )
    doctor_p.add_argument(
        "--fix",
        action="store_true",
        help="Apply missing volatile ignore rules directly to the ignore file.",
    )
    doctor_p.add_argument(
        "--fail-on-issues",
        action="store_true",
        help="Exit with code 1 if unignored volatile paths remain.",
    )
    doctor_p.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )
    doctor_p.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color sequences in terminal output.",
    )

    return parser


def _validate_thresholds(ttl_seconds: float, min_tokens: int, err: TextIO) -> bool:
    if ttl_seconds < 0.0:
        err.write("error: --ttl-seconds must be non-negative\n")
        return False
    if min_tokens < 0:
        err.write("error: --min-tokens must be non-negative\n")
        return False
    return True


def _cmd_scan(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    if not _validate_thresholds(args.ttl_seconds, args.min_tokens, err):
        return 2

    discovered: list[Path] = []
    seen: set[Path] = set()

    if args.paths:
        roots = [Path(raw) for raw in args.paths]
        for root in roots:
            if not root.exists():
                err.write(f"error: path not found: {root}\n")
                return 2
            for item in discover_transcripts(root):
                resolved = item.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    discovered.append(item)
    else:
        for root in default_transcript_dirs():
            for item in discover_transcripts(root):
                resolved = item.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    discovered.append(item)

    harness = _HARNESS_MAP[args.harness]
    config = AnalyzerConfig(
        ttl_seconds=args.ttl_seconds,
        min_rebuilt_tokens=args.min_tokens,
    )
    reports: list[SessionReport] = [
        analyze_transcript(path, harness=harness, config=config) for path in discovered
    ]

    if args.format == "json":
        rendered = render_json_scan(reports)
    elif args.format == "sarif":
        rendered = render_sarif_scan(reports)
    else:
        use_color = _should_use_color(args.no_color, out)
        rendered = render_terminal_scan(reports, use_color=use_color)

    out.write(rendered + "\n")
    has_preventable = any(ev.preventable for rep in reports for ev in rep.events)
    if args.fail_on_waste and has_preventable:
        return 1
    return 0


def _cmd_explain(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    if not _validate_thresholds(args.ttl_seconds, args.min_tokens, err):
        return 2

    target = Path(args.path)
    if not target.is_file():
        err.write(f"error: transcript file not found: {target}\n")
        return 2

    harness = _HARNESS_MAP[args.harness]
    config = AnalyzerConfig(
        ttl_seconds=args.ttl_seconds,
        min_rebuilt_tokens=args.min_tokens,
    )
    report = analyze_transcript(target, harness=harness, config=config)

    if args.format == "json":
        rendered = render_json_scan([report])
    elif args.format == "sarif":
        rendered = render_sarif_scan([report])
    else:
        use_color = _should_use_color(args.no_color, out)
        rendered = render_terminal_explain(report, use_color=use_color)

    out.write(rendered + "\n")
    return 0


def _cmd_doctor(args: argparse.Namespace, out: TextIO, err: TextIO) -> int:
    target = Path(args.path)
    if not target.is_dir():
        err.write(f"error: workspace directory not found: {target}\n")
        return 2

    report = audit_workspace_ignores(target, ignore_filename=args.ignore_file)
    applied = False
    if args.fix and report.issues:
        apply_ignore_patch(report)
        applied = True

    if args.format == "json":
        rendered = render_json_doctor(report, applied=applied)
    else:
        use_color = _should_use_color(args.no_color, out)
        rendered = render_terminal_doctor(
            report,
            show_patch=args.patch,
            use_color=use_color,
        )
        if applied:
            rendered = f"{rendered}\nApplied {len(report.issues)} rule(s) to {report.ignore_file}"

    out.write(rendered + "\n")
    if args.fail_on_issues and report.issues and not applied:
        return 1
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entry point returning an integer process exit code."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "scan":
        return _cmd_scan(args, out, err)
    if args.command == "explain":
        return _cmd_explain(args, out, err)
    if args.command == "doctor":
        return _cmd_doctor(args, out, err)

    parser.print_help(file=out)
    return 0
