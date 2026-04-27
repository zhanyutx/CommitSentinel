"""Semgrep execution helpers."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from commitsentinel.subprocess_utils import command_exists, run_command


class SemgrepFinding(BaseModel):
    path: str
    line: int | None = None
    rule_id: str
    message: str
    severity: str = "MEDIUM"


class SemgrepReport(BaseModel):
    findings: list[SemgrepFinding] = Field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


def run_semgrep(file_path: str | Path, ruleset: str = "p/default", *, deleted: bool = False) -> SemgrepReport:
    target = Path(file_path)
    if deleted:
        return SemgrepReport(skipped=True, skip_reason="deleted_file")
    if not target.exists():
        return SemgrepReport(skipped=True, warnings=[f"Semgrep skipped; file not found: {target}"])
    if not command_exists("semgrep"):
        return SemgrepReport(
            skipped=True,
            warnings=["Semgrep not found in PATH or alongside the active CommitSentinel interpreter; skipping security rules."],
        )

    result = run_command(
        ["semgrep", "--json", "--config", ruleset, str(target)],
        cwd=target.parent,
        timeout=90,
        check=False,
    )
    if result.returncode not in (0, 1):
        return SemgrepReport(skipped=True, warnings=[result.stderr.strip() or "Semgrep execution failed."])

    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return SemgrepReport(skipped=True, warnings=["Semgrep returned invalid JSON."])

    findings = []
    for item in payload.get("results", []):
        start = item.get("start", {})
        extra = item.get("extra", {})
        findings.append(
            SemgrepFinding(
                path=item.get("path", str(target)),
                line=start.get("line"),
                rule_id=item.get("check_id", "unknown"),
                message=extra.get("message", ""),
                severity=str(extra.get("severity", "MEDIUM")).upper(),
            )
        )
    return SemgrepReport(findings=findings)
