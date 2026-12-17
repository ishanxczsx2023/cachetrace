"""Workspace ignore-hygiene auditor and unified patch generator."""

from __future__ import annotations

from cachetrace.linter.ignore_check import (
    DoctorReport,
    apply_ignore_patch,
    audit_workspace_ignores,
    render_ignore_patch,
)

__all__ = [
    "DoctorReport",
    "apply_ignore_patch",
    "audit_workspace_ignores",
    "render_ignore_patch",
]
