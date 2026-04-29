"""Ruff execution helpers."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from commitsentinel.errors import ToolExecutionError
from commitsentinel.subprocess_utils import command_exists, run_command


PYTHON_SUFFIXES = {".py", ".pyi"}


class RuffMessage(BaseModel):
    path: str
    line: int | None = None
    column: int | None = None
    code: str = ""
    message: str = ""
    url: str | None = None


class RuffReport(BaseModel):
    messages: list[RuffMessage] = Field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


def run_ruff(file_path: str | Path, *, deleted: bool = False) -> RuffReport:
    """Run Ruff for a single Python file and return parsed JSON findings."""
    target = Path(file_path)
    if deleted:
        return RuffReport(skipped=True, skip_reason="deleted_file")
    if target.suffix.lower() not in PYTHON_SUFFIXES:
        return RuffReport(skipped=True, skip_reason="non_python_file")
    if not target.exists():
        return RuffReport(skipped=True, warnings=[f"Ruff skipped; file not found: {target}"])
    if not command_exists("ruff"):
        return RuffReport(
            skipped=True,
            warnings=[
                "ruff not found in PATH or alongside the active CommitSentinel interpreter; "
                "skipping Ruff lint checks."
            ],
        )

    try:
        result = run_command(
            ["ruff", "check", "--output-format=json", target.name],
            cwd=target.parent,
            check=False,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return RuffReport(
            skipped=True,
            warnings=["ruff timed out; skipping Ruff lint checks."],
        )
    except ToolExecutionError as exc:
        return RuffReport(skipped=True, warnings=[f"ruff execution failed: {exc}"])

    payload = result.stdout.strip() or "[]"
    try:
        raw_messages = json.loads(payload)
    except json.JSONDecodeError:
        return RuffReport(
            skipped=True,
            warnings=["ruff returned non-JSON output; skipping Ruff lint findings."],
        )
    if not isinstance(raw_messages, list):
        return RuffReport(
            skipped=True,
            warnings=["ruff returned JSON in an unexpected shape; skipping Ruff lint findings."],
        )

    messages = [
        _ruff_message_from_item(item, target)
        for item in raw_messages
        if isinstance(item, dict)
    ]
    warnings: list[str] = []
    if result.returncode not in (0, 1) and not messages:
        warnings.append(
            result.stderr.strip() or f"ruff execution failed with exit code {result.returncode}."
        )
    return RuffReport(messages=messages, warnings=warnings)


def _ruff_message_from_item(item: dict[str, Any], target: Path) -> RuffMessage:
    location = item.get("location") if isinstance(item.get("location"), dict) else {}
    return RuffMessage(
        path=str(item.get("filename") or item.get("path") or target),
        line=_optional_int(location.get("row")),
        column=_optional_int(location.get("column")),
        code=str(item.get("code") or ""),
        message=str(item.get("message") or ""),
        url=item.get("url") if isinstance(item.get("url"), str) else None,
    )


def _optional_int(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    return None
