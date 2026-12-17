"""Terminal, JSON, and SARIF 2.1.0 renderers for cachetrace reports."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from cachetrace import __version__
from cachetrace.linter import DoctorReport, render_ignore_patch
from cachetrace.models import CacheEvent, SessionReport, Severity

_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_RED = "\033[31m"
_ANSI_YELLOW = "\033[33m"
_ANSI_GREEN = "\033[32m"
_ANSI_CYAN = "\033[36m"

_SEVERITY_LABELS: dict[Severity, tuple[str, str]] = {
    Severity.ERROR: ("[ERROR]", _ANSI_RED),
    Severity.WARNING: ("[WARN]", _ANSI_YELLOW),
    Severity.INFO: ("[INFO]", _ANSI_CYAN),
}

_SARIF_LEVELS: dict[Severity, str] = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "note",
}

_SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/"
    "sarif-2.1/schema/sarif-schema-2.1.0.json"
)


def _style(text: str, code: str, *, use_color: bool) -> str:
    return f"{code}{text}{_ANSI_RESET}" if use_color else text


def _severity_tag(severity: Severity, *, use_color: bool) -> str:
    label, color = _SEVERITY_LABELS[severity]
    return _style(label, color, use_color=use_color)


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 3] + "..."


def render_terminal_scan(
    reports: Sequence[SessionReport],
    *,
    use_color: bool = True,
) -> str:
    """Render an ASCII summary table for one or more analyzed transcripts."""
    if not reports:
        return "No JSONL transcripts found."

    headers = ("Session", "Harness", "Turns", "Hit%", "Busts", "Waste USD", "Top Cause")
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    total_turns = 0
    total_prompt = 0
    total_read = 0
    total_busts = 0
    total_waste = 0.0

    for rep in reports:
        preventable = [ev for ev in rep.events if ev.preventable]
        top_cause = preventable[0].cause.value if preventable else "-"
        total_turns += rep.turn_count
        total_prompt += rep.total_prompt_tokens
        total_read += rep.total_cache_read_tokens
        total_busts += len(preventable)
        total_waste += rep.total_preventable_waste_usd
        rows.append(
            (
                _truncate(rep.session_id, 22),
                rep.harness.value,
                str(rep.turn_count),
                f"{rep.overall_cache_hit_ratio * 100.0:5.1f}%",
                str(len(preventable)),
                f"${rep.total_preventable_waste_usd:.4f}",
                _truncate(top_cause, 24),
            )
        )

    widths = [
        max(len(headers[col]), max(len(row[col]) for row in rows)) for col in range(len(headers))
    ]
    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def _fmt_row(values: tuple[str, ...]) -> str:
        cells = [f" {values[i]:<{widths[i]}} " for i in range(len(values))]
        return "|" + "|".join(cells) + "|"

    overall_hit = (total_read / total_prompt * 100.0) if total_prompt > 0 else 0.0
    summary_color = _ANSI_RED if total_busts > 0 else _ANSI_GREEN
    summary_line = (
        f"Total: {len(reports)} session(s) | {total_turns} turns | "
        f"{overall_hit:.1f}% cache hit | {total_busts} preventable bust(s) | "
        f"${total_waste:.4f} est. waste"
    )

    lines = [
        _style(f"cachetrace v{__version__} - prompt-cache audit", _ANSI_BOLD, use_color=use_color),
        sep,
        _fmt_row(headers),
        sep,
    ]
    lines.extend(_fmt_row(row) for row in rows)
    lines.append(sep)
    lines.append(_style(summary_line, summary_color, use_color=use_color))
    return "\n".join(lines)


def render_terminal_explain(report: SessionReport, *, use_color: bool = True) -> str:
    """Render a detailed turn-by-turn diagnostic report for one transcript."""
    header = _style(f"Session: {report.session_id}", _ANSI_BOLD, use_color=use_color)
    lines = [
        header,
        f"File:    {report.file_path}",
        f"Harness: {report.harness.value} | Model: {report.model or 'unknown'}",
        (
            f"Turns:   {report.turn_count} | Prompt Tokens: {report.total_prompt_tokens:,} | "
            f"Hit Ratio: {report.overall_cache_hit_ratio * 100.0:.1f}%"
        ),
        f"Waste:   ${report.total_preventable_waste_usd:.4f} (preventable estimate)",
        "",
    ]
    if not report.events:
        lines.append(
            _style(
                "No cache invalidations detected in this session.",
                _ANSI_GREEN,
                use_color=use_color,
            )
        )
        return "\n".join(lines)

    for ev in report.events:
        tag = _severity_tag(ev.severity, use_color=use_color)
        preventable_flag = "preventable" if ev.preventable else "expected"
        lines.append(
            f"{tag} turn={ev.turn_index} line={ev.source_line} "
            f"cause={ev.cause.value} ({preventable_flag}) "
            f"rebuilt={ev.rebuilt_tokens:,} waste=${ev.estimated_waste_usd:.4f}"
        )
        lines.append(f"  Summary: {ev.summary}")
        lines.append(f"  Fix:     {ev.remediation}")
    return "\n".join(lines)


def render_terminal_doctor(
    report: DoctorReport,
    *,
    show_patch: bool = False,
    use_color: bool = True,
) -> str:
    """Render workspace .claudeignore hygiene findings and optional unified diff."""
    ignore_state = "exists" if report.ignore_file_exists else "missing"
    lines = [
        _style("cachetrace doctor - workspace ignore audit", _ANSI_BOLD, use_color=use_color),
        f"Root:        {report.root_path}",
        f"Ignore file: {report.ignore_file} ({ignore_state})",
        "",
    ]
    if not report.issues:
        lines.append(
            _style(
                "OK: No unignored volatile workspace paths detected.",
                _ANSI_GREEN,
                use_color=use_color,
            )
        )
        return "\n".join(lines)

    for issue in report.issues:
        tag = _severity_tag(issue.severity, use_color=use_color)
        lines.append(f"{tag} {issue.path_pattern:<16} {issue.reason}")

    if show_patch:
        patch = render_ignore_patch(report)
        if patch:
            lines.append("")
            lines.append(patch.rstrip("\n"))

    return "\n".join(lines)


def _event_to_dict(ev: CacheEvent) -> dict[str, Any]:
    return {
        "turn_index": ev.turn_index,
        "source_line": ev.source_line,
        "cause": ev.cause.value,
        "severity": ev.severity.value,
        "preventable": ev.preventable,
        "rebuilt_tokens": ev.rebuilt_tokens,
        "estimated_waste_usd": round(ev.estimated_waste_usd, 6),
        "summary": ev.summary,
        "remediation": ev.remediation,
    }


def _report_to_dict(rep: SessionReport) -> dict[str, Any]:
    return {
        "file_path": rep.file_path,
        "harness": rep.harness.value,
        "session_id": rep.session_id,
        "model": rep.model,
        "turn_count": rep.turn_count,
        "total_prompt_tokens": rep.total_prompt_tokens,
        "total_cache_read_tokens": rep.total_cache_read_tokens,
        "total_cache_creation_tokens": rep.total_cache_creation_tokens,
        "overall_cache_hit_ratio": round(rep.overall_cache_hit_ratio, 6),
        "total_preventable_waste_usd": round(rep.total_preventable_waste_usd, 6),
        "events": [_event_to_dict(ev) for ev in rep.events],
    }


def render_json_scan(reports: Sequence[SessionReport]) -> str:
    """Serialize scan or explain session reports as deterministic indented JSON."""
    total_prompt = sum(r.total_prompt_tokens for r in reports)
    total_read = sum(r.total_cache_read_tokens for r in reports)
    total_waste = sum(r.total_preventable_waste_usd for r in reports)
    preventable_busts = sum(sum(1 for ev in r.events if ev.preventable) for r in reports)
    payload: dict[str, Any] = {
        "tool": "cachetrace",
        "version": __version__,
        "summary": {
            "session_count": len(reports),
            "turn_count": sum(r.turn_count for r in reports),
            "total_prompt_tokens": total_prompt,
            "total_cache_read_tokens": total_read,
            "overall_cache_hit_ratio": round(
                total_read / total_prompt if total_prompt > 0 else 0.0,
                6,
            ),
            "preventable_bust_count": preventable_busts,
            "total_preventable_waste_usd": round(total_waste, 6),
        },
        "sessions": [_report_to_dict(r) for r in reports],
    }
    return json.dumps(payload, indent=2)


def render_json_doctor(report: DoctorReport, *, applied: bool = False) -> str:
    """Serialize a workspace ignore-doctor report as indented JSON."""
    payload: dict[str, Any] = {
        "tool": "cachetrace",
        "version": __version__,
        "root_path": report.root_path,
        "ignore_file": report.ignore_file,
        "ignore_file_exists": report.ignore_file_exists,
        "applied": applied,
        "issue_count": len(report.issues),
        "issues": [
            {
                "path_pattern": issue.path_pattern,
                "severity": issue.severity.value,
                "reason": issue.reason,
                "suggested_rule": issue.suggested_rule,
            }
            for issue in report.issues
        ],
        "patch": render_ignore_patch(report),
    }
    return json.dumps(payload, indent=2)


def render_sarif_scan(reports: Sequence[SessionReport]) -> str:
    """Serialize preventable cache-invalidation findings as SARIF 2.1.0 JSON."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for rep in reports:
        artifact_uri = Path(rep.file_path).as_posix()
        for ev in rep.events:
            if not ev.preventable:
                continue
            rule_id = f"cachetrace/{ev.cause.value}"
            if rule_id not in rules_by_id:
                rules_by_id[rule_id] = {
                    "id": rule_id,
                    "name": ev.cause.value,
                    "shortDescription": {"text": ev.summary},
                    "help": {"text": ev.remediation},
                    "defaultConfiguration": {"level": _SARIF_LEVELS[ev.severity]},
                }
            results.append(
                {
                    "ruleId": rule_id,
                    "level": _SARIF_LEVELS[ev.severity],
                    "message": {
                        "text": (
                            f"{ev.summary} Rebuilt {ev.rebuilt_tokens:,} tokens "
                            f"(~${ev.estimated_waste_usd:.4f} waste). {ev.remediation}"
                        )
                    },
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": artifact_uri},
                                "region": {"startLine": max(1, ev.source_line)},
                            }
                        }
                    ],
                }
            )

    sarif: dict[str, Any] = {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "cachetrace",
                        "version": __version__,
                        "informationUri": "https://github.com/ishanxczsx2023/cachetrace",
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2)
