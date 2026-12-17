"""Deterministic unit tests for CLI subcommands, formatters, and SARIF output."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cachetrace.cli import default_transcript_dirs, main
from cachetrace.formatters import render_terminal_doctor, render_terminal_scan
from cachetrace.linter import DoctorReport

FIXTURES_DIR = Path(__file__).parent / "fixtures"
SRC_DIR = Path(__file__).resolve().parent.parent / "src"


class _FakeTTY(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_cli_help_and_version(capsys: pytest.CaptureFixture[str]) -> None:
    out = io.StringIO()
    err = io.StringIO()
    assert main([], stdout=out, stderr=err) == 0
    assert "cachetrace" in out.getvalue()
    assert err.getvalue() == ""

    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "cachetrace 0.1.0" in captured.out


def test_python_dash_m_entrypoint() -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC_DIR)
    proc = subprocess.run(
        [sys.executable, "-m", "cachetrace", "--version"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0
    assert "cachetrace 0.1.0" in proc.stdout


def test_scan_fixtures_text_json_and_sarif() -> None:
    out_txt = io.StringIO()
    err_txt = io.StringIO()
    rc = main(["scan", str(FIXTURES_DIR), "--no-color"], stdout=out_txt, stderr=err_txt)
    assert rc == 0
    assert err_txt.getvalue() == ""
    text = out_txt.getvalue()
    assert "Total: 12 session(s)" in text
    assert "codex_cache_regression" in text or "cx-reg-10" in text
    assert "\033[" not in text

    out_json = io.StringIO()
    assert main(["scan", str(FIXTURES_DIR), "--format", "json"], stdout=out_json) == 0
    payload = json.loads(out_json.getvalue())
    assert payload["tool"] == "cachetrace"
    assert payload["summary"]["session_count"] == 12
    assert payload["summary"]["preventable_bust_count"] >= 5
    assert payload["summary"]["total_preventable_waste_usd"] > 0.0

    out_sarif = io.StringIO()
    assert main(["scan", str(FIXTURES_DIR), "--format", "sarif"], stdout=out_sarif) == 0
    sarif = json.loads(out_sarif.getvalue())
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "cachetrace"
    assert len(run["results"]) >= 5
    first_loc = run["results"][0]["locations"][0]["physicalLocation"]
    assert "\\" not in first_loc["artifactLocation"]["uri"]
    assert first_loc["region"]["startLine"] >= 1


def test_scan_fail_on_waste_and_deduplication() -> None:
    healthy = FIXTURES_DIR / "codex_healthy_rollout.jsonl"
    bust = FIXTURES_DIR / "codex_cache_regression_image.jsonl"

    out_ok = io.StringIO()
    assert main(["scan", str(healthy), "--fail-on-waste"], stdout=out_ok) == 0

    out_fail = io.StringIO()
    assert (
        main(["scan", str(bust), str(bust), "--fail-on-waste", "--format", "json"], stdout=out_fail)
        == 1
    )
    data = json.loads(out_fail.getvalue())
    assert data["summary"]["session_count"] == 1


def test_scan_color_tty_and_no_color_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    tty_out = _FakeTTY()
    assert main(["scan", str(FIXTURES_DIR / "codex_healthy_rollout.jsonl")], stdout=tty_out) == 0
    assert "\033[" in tty_out.getvalue()

    monkeypatch.setenv("NO_COLOR", "1")
    tty_no_color = _FakeTTY()
    assert (
        main(["scan", str(FIXTURES_DIR / "codex_healthy_rollout.jsonl")], stdout=tty_no_color) == 0
    )
    assert "\033[" not in tty_no_color.getvalue()


def test_scan_default_discovery_and_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    codex_dir = tmp_path / ".codex" / "sessions"
    codex_dir.mkdir(parents=True)
    src_fixture = FIXTURES_DIR / "codex_healthy_rollout.jsonl"
    (codex_dir / "rollout-01.jsonl").write_text(
        src_fixture.read_text(encoding="utf-8"), encoding="utf-8"
    )

    assert default_transcript_dirs(tmp_path) == [codex_dir]
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    out = io.StringIO()
    assert main(["scan", "--format", "json"], stdout=out) == 0
    assert json.loads(out.getvalue())["summary"]["session_count"] == 1

    err = io.StringIO()
    assert main(["scan", str(tmp_path / "missing.jsonl")], stdout=io.StringIO(), stderr=err) == 2
    assert "path not found" in err.getvalue()

    err_ttl = io.StringIO()
    assert main(["scan", "--ttl-seconds", "-5"], stdout=io.StringIO(), stderr=err_ttl) == 2
    assert "--ttl-seconds" in err_ttl.getvalue()

    err_tok = io.StringIO()
    assert main(["scan", "--min-tokens", "-1"], stdout=io.StringIO(), stderr=err_tok) == 2
    assert "--min-tokens" in err_tok.getvalue()


def test_explain_subcommand_formats_and_errors(tmp_path: Path) -> None:
    target = FIXTURES_DIR / "claude_tools_changed.jsonl"
    out_txt = io.StringIO()
    assert main(["explain", str(target), "--harness", "claude", "--no-color"], stdout=out_txt) == 0
    rendered = out_txt.getvalue()
    assert "tools_changed" in rendered
    assert "Summary:" in rendered
    assert "Fix:" in rendered

    healthy = FIXTURES_DIR / "codex_duplicate_ui_refresh.jsonl"
    out_clean = io.StringIO()
    assert main(["explain", str(healthy), "--no-color"], stdout=out_clean) == 0
    assert "No cache invalidations detected" in out_clean.getvalue()

    out_json = io.StringIO()
    assert main(["explain", str(target), "--format", "json"], stdout=out_json) == 0
    assert json.loads(out_json.getvalue())["sessions"][0]["session_id"] == "cl-tools-02"

    out_sarif = io.StringIO()
    assert main(["explain", str(target), "--format", "sarif"], stdout=out_sarif) == 0
    assert json.loads(out_sarif.getvalue())["runs"][0]["results"][0]["ruleId"] == (
        "cachetrace/tools_changed"
    )

    err = io.StringIO()
    assert main(["explain", str(tmp_path / "nope.jsonl")], stdout=io.StringIO(), stderr=err) == 2
    assert "not found" in err.getvalue()

    err_bad = io.StringIO()
    assert (
        main(["explain", str(target), "--ttl-seconds", "-1"], stdout=io.StringIO(), stderr=err_bad)
        == 2
    )


def test_doctor_subcommand_patch_fix_and_json(tmp_path: Path) -> None:
    (tmp_path / "dist").mkdir()
    (tmp_path / "graphify-out").mkdir()

    out_patch = io.StringIO()
    rc_fail = main(
        ["doctor", str(tmp_path), "--patch", "--fail-on-issues", "--no-color"],
        stdout=out_patch,
    )
    assert rc_fail == 1
    patch_text = out_patch.getvalue()
    assert "graphify-out/" in patch_text
    assert "+++ b/.claudeignore" in patch_text

    out_json = io.StringIO()
    assert main(["doctor", str(tmp_path), "--format", "json"], stdout=out_json) == 0
    doc_payload = json.loads(out_json.getvalue())
    assert doc_payload["issue_count"] == 2
    assert doc_payload["applied"] is False

    out_fix = io.StringIO()
    assert (
        main(["doctor", str(tmp_path), "--fix", "--fail-on-issues", "--no-color"], stdout=out_fix)
        == 0
    )
    assert "Applied 2 rule(s)" in out_fix.getvalue()

    out_clean = io.StringIO()
    assert main(["doctor", str(tmp_path), "--fail-on-issues", "--no-color"], stdout=out_clean) == 0
    assert "OK:" in out_clean.getvalue()

    err = io.StringIO()
    assert main(["doctor", str(tmp_path / "missing-dir")], stdout=io.StringIO(), stderr=err) == 2
    assert "not found" in err.getvalue()


def test_empty_formatter_helpers() -> None:
    assert render_terminal_scan([], use_color=False) == "No JSONL transcripts found."
    empty_doc = DoctorReport(
        root_path="/tmp/demo",
        ignore_file="/tmp/demo/.claudeignore",
        ignore_file_exists=True,
        issues=(),
    )
    assert "OK:" in render_terminal_doctor(empty_doc, show_patch=True, use_color=False)
