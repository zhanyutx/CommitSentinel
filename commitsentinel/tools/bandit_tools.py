"""Bandit execution helpers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from commitsentinel.errors import ToolExecutionError
from commitsentinel.subprocess_utils import command_exists, run_command


PYTHON_SUFFIXES = {".py", ".pyi"}


class BanditIssue(BaseModel):
    path: str
    line: int | None = None
    test_id: str = ""
    test_name: str = ""
    issue_text: str = ""
    severity: str = "LOW"
    confidence: str = "LOW"
    code: str | None = None
    more_info: str | None = None


class BanditReport(BaseModel):
    issues: list[BanditIssue] = Field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


def run_bandit(file_path: str | Path, *, deleted: bool = False) -> BanditReport:
    """Run Bandit for a single Python file and return parsed JSON findings."""
    target = Path(file_path)
    if deleted:
        return BanditReport(skipped=True, skip_reason="deleted_file")
    if target.suffix.lower() not in PYTHON_SUFFIXES:
        return BanditReport(skipped=True, skip_reason="non_python_file")
    if not target.exists():
        return BanditReport(skipped=True, warnings=[f"Bandit skipped; file not found: {target}"])
    if not command_exists("bandit"):
        return BanditReport(
            skipped=True,
            warnings=[
                "bandit not found in PATH or alongside the active CommitSentinel interpreter; "
                "skipping Bandit security checks."
            ],
        )

    try:
        result = run_command(
            ["bandit", "-f", "json", target.name],
            cwd=target.parent,
            check=False,
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        return BanditReport(
            skipped=True,
            warnings=["bandit timed out; skipping Bandit security checks."],
        )
    except ToolExecutionError as exc:
        return BanditReport(skipped=True, warnings=[f"bandit execution failed: {exc}"])

    payload = result.stdout.strip() or "{}"
    try:
        raw_report = json.loads(payload)
    except json.JSONDecodeError:
        return BanditReport(
            skipped=True,
            warnings=["bandit returned non-JSON output; skipping Bandit security findings."],
        )
    if not isinstance(raw_report, dict):
        return BanditReport(
            skipped=True,
            warnings=[
                "bandit returned JSON in an unexpected shape; "
                "skipping Bandit security findings."
            ],
        )

    issues = [
        _bandit_issue_from_item(item, target)
        for item in raw_report.get("results", [])
        if isinstance(item, dict)
    ]
    warnings = _bandit_errors_from_payload(raw_report)
    if result.returncode not in (0, 1) and not issues:
        warnings.append(
            result.stderr.strip() or f"bandit execution failed with exit code {result.returncode}."
        )
    return BanditReport(issues=issues, warnings=warnings)


def _bandit_issue_from_item(item: dict[str, Any], target: Path) -> BanditIssue:
    return BanditIssue(
        path=str(item.get("filename") or target),
        line=_optional_int(item.get("line_number")),
        test_id=str(item.get("test_id") or ""),
        test_name=str(item.get("test_name") or ""),
        issue_text=str(item.get("issue_text") or ""),
        severity=str(item.get("issue_severity") or "LOW").upper(),
        confidence=str(item.get("issue_confidence") or "LOW").upper(),
        code=item.get("code") if isinstance(item.get("code"), str) else None,
        more_info=item.get("more_info") if isinstance(item.get("more_info"), str) else None,
    )


def _bandit_errors_from_payload(payload: dict[str, Any]) -> list[str]:
    errors = payload.get("errors", [])
    if not isinstance(errors, list):
        return []
    warnings: list[str] = []
    for item in errors:
        if isinstance(item, str):
            warnings.append(item)
        elif isinstance(item, dict):
            reason = item.get("reason") or item.get("message") or item.get("filename")
            if reason:
                warnings.append(f"bandit reported an analysis error: {reason}")
    return warnings


def _optional_int(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    return None
