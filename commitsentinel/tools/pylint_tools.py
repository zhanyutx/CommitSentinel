"""Pylint execution helpers."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from pydantic import BaseModel, Field

from commitsentinel.subprocess_utils import command_exists, run_command

LOW_SIGNAL_TEST_SYMBOLS = {
    "invalid-name",
    "missing-class-docstring",
    "missing-function-docstring",
    "missing-module-docstring",
    "protected-access",
    "redefined-outer-name",
    "unused-argument",
}
FRAMEWORK_DYNAMIC_SYMBOLS = {"no-member", "no-name-in-module"}
FRAMEWORK_HINTS = (
    "basemodel",
    "computed_field",
    "field_serializer",
    "field_validator",
    "fixture",
    "model_dump",
    "model_dump_json",
    "model_validate",
    "pydantic",
    "pytest",
)
FRAMEWORK_MESSAGE_HINTS = ("fieldinfo", "modelprivateattr", "pydantic")
LOGIC_WARNING_SYMBOLS = {
    "bare-except",
    "broad-exception-caught",
    "broad-exception-raised",
    "dangerous-default-value",
    "eval-used",
    "exec-used",
    "lost-exception",
    "misplaced-bare-raise",
    "possibly-used-before-assignment",
    "raise-missing-from",
    "undefined-loop-variable",
    "used-before-assignment",
}


class LintMessage(BaseModel):
    path: str
    line: int | None = None
    symbol: str = ""
    message_id: str = ""
    message: str = ""
    category: str = ""


class LintReport(BaseModel):
    messages: list[LintMessage] = Field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    analysis_notes: list[str] = Field(default_factory=list)


def _is_test_path(target: Path) -> bool:
    lowered_parts = [part.lower() for part in target.parts]
    if any(part in {"tests", "test"} for part in lowered_parts):
        return True
    stem = target.stem.lower()
    return stem.startswith("test_") or stem.endswith("_test") or target.name == "conftest.py"


def _source_line(lines: list[str], line_number: int | None) -> str:
    if line_number is None or line_number <= 0 or line_number > len(lines):
        return ""
    return lines[line_number - 1].strip()


def _downgrade_reason(message: LintMessage, *, target: Path, file_text: str, lines: list[str]) -> str | None:
    source_line = _source_line(lines, message.line).lower()
    file_context = file_text.lower()
    message_text = message.message.lower()

    if message.symbol == "import-error":
        return "runtime_import_overlap"
    if message.message_id.startswith("C"):
        return "test_style_noise" if _is_test_path(target) else "convention_only"
    if _is_test_path(target) and message.symbol in LOW_SIGNAL_TEST_SYMBOLS:
        return "test_style_noise"
    if message.symbol in FRAMEWORK_DYNAMIC_SYMBOLS and (
        any(marker in f"{source_line}\n{file_context}" for marker in FRAMEWORK_HINTS)
        or any(marker in message_text for marker in FRAMEWORK_MESSAGE_HINTS)
    ):
        return "framework_dynamic"
    if message.message_id.startswith("W") and message.symbol not in LOGIC_WARNING_SYMBOLS:
        return "non_logic_warning"
    return None


def _summarize_downgraded_messages(target: Path, buckets: dict[str, list[LintMessage]]) -> list[str]:
    notes: list[str] = []
    for reason, entries in buckets.items():
        symbols = ", ".join(sorted({entry.symbol for entry in entries if entry.symbol})) or "unknown"
        count = len(entries)
        if reason == "test_style_noise":
            notes.append(
                f"Moved {count} low-signal pylint findings in {target} to analysis notes because test-only docstring/fixture style noise should not crowd logic review ({symbols})."
            )
        elif reason == "framework_dynamic":
            notes.append(
                f"Downgraded {count} pylint findings in {target} because pytest/Pydantic-style dynamic behavior makes them unreliable without runtime evidence ({symbols})."
            )
        elif reason == "runtime_import_overlap":
            notes.append(
                f"Moved {count} pylint import-resolution findings in {target} to analysis notes because runtime import/API mismatches are handled by the hallucination specialist ({symbols})."
            )
        elif reason == "non_logic_warning":
            notes.append(
                f"Moved {count} low-signal pylint warnings in {target} to analysis notes so the logic auditor stays focused on behavioral regressions ({symbols})."
            )
        else:
            notes.append(
                f"Moved {count} pylint convention findings in {target} to analysis notes because style-only lint output is not treated as a primary logic defect ({symbols})."
            )
    return notes


def execute_pylint(file_path: str | Path, *, deleted: bool = False) -> LintReport:
    target = Path(file_path)
    if deleted:
        return LintReport(skipped=True, skip_reason="deleted_file")
    if not target.exists():
        return LintReport(skipped=True, warnings=[f"Pylint skipped; file not found: {target}"])
    if not command_exists("pylint"):
        return LintReport(
            skipped=True,
            warnings=["pylint not found in PATH or alongside the active CommitSentinel interpreter; skipping logic lint checks."],
        )
    try:
        file_text = target.read_text()
    except (OSError, UnicodeDecodeError):
        file_text = ""
    lines = file_text.splitlines()

    result = run_command(
        ["pylint", "--output-format=json", str(target)],
        cwd=target.parent,
        check=False,
        timeout=60,
    )
    payload = result.stdout.strip() or "[]"
    try:
        raw_messages = json.loads(payload)
    except json.JSONDecodeError:
        return LintReport(skipped=True, warnings=["pylint returned non-JSON output; skipping lint findings."])

    actionable_messages: list[LintMessage] = []
    downgraded_messages: dict[str, list[LintMessage]] = defaultdict(list)
    for item in raw_messages:
        message_id = str(item.get("message-id", ""))
        if not message_id.startswith(("E", "W", "C")):
            continue
        message = LintMessage(
            path=item.get("path", str(target)),
            line=item.get("line"),
            symbol=item.get("symbol", ""),
            message_id=message_id,
            message=item.get("message", ""),
            category=item.get("type", ""),
        )
        reason = _downgrade_reason(message, target=target, file_text=file_text, lines=lines)
        if reason is None:
            actionable_messages.append(message)
        else:
            downgraded_messages[reason].append(message)
    warnings: list[str] = []
    if result.returncode != 0 and actionable_messages:
        warnings.append(f"pylint returned findings with exit code {result.returncode}.")
    return LintReport(
        messages=actionable_messages,
        warnings=warnings,
        analysis_notes=_summarize_downgraded_messages(target, downgraded_messages),
    )
