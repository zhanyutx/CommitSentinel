"""Collectors that normalize local tool output into evidence bundle entries."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import ChangedFile, DiffContext
from commitsentinel.models.evidence import (
    EvidenceConfidence,
    EvidenceSeverity,
    TestSignal,
    ToolEvidence,
)
from commitsentinel.tools.coverage_tools import (
    assess_error_path_test_gap,
    changed_function_names_from_file,
    extract_new_functions,
    find_existing_tests,
    run_coverage_check,
)
from commitsentinel.tools.bandit_tools import BanditIssue, run_bandit
from commitsentinel.tools.import_checker import check_imports
from commitsentinel.tools.pylint_tools import LintMessage, execute_pylint
from commitsentinel.tools.ruff_tools import RuffMessage, run_ruff
from commitsentinel.tools.secret_scanner import scan_for_secrets
from commitsentinel.tools.semgrep_tools import run_semgrep
from commitsentinel.tools.signature_checker import (
    check_attribute_access,
    validate_function_signatures,
)


@dataclass(slots=True)
class EvidenceCollectionResult:
    tool_evidence: list[ToolEvidence] = field(default_factory=list)
    test_signals: list[TestSignal] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def collect_pylint_evidence(
    diff_context: DiffContext,
    config: SentinelConfig,
) -> EvidenceCollectionResult:
    """Collect pylint output as non-authoritative logic evidence."""
    if not config.tools.pylint_enabled:
        return EvidenceCollectionResult()

    result = EvidenceCollectionResult()
    for changed_file in _iter_python_post_images(diff_context):
        report = execute_pylint(
            diff_context.project_root / changed_file.path,
            deleted=changed_file.is_deleted,
        )
        result.warnings.extend(report.warnings)
        result.warnings.extend(report.analysis_notes)
        result.tool_evidence.extend(
            _pylint_message_to_evidence(changed_file, message)
            for message in report.messages
        )
    return result


def collect_ruff_evidence(
    diff_context: DiffContext,
    config: SentinelConfig,
) -> EvidenceCollectionResult:
    """Collect Ruff lint output as non-authoritative lint evidence."""
    if not config.tools.ruff_enabled:
        return EvidenceCollectionResult()

    result = EvidenceCollectionResult()
    for changed_file in _iter_python_post_images(diff_context):
        report = run_ruff(
            diff_context.project_root / changed_file.path,
            deleted=changed_file.is_deleted,
        )
        result.warnings.extend(report.warnings)
        result.tool_evidence.extend(
            _ruff_message_to_evidence(changed_file, message)
            for message in report.messages
        )
    return result


def collect_semgrep_evidence(
    diff_context: DiffContext,
    config: SentinelConfig,
) -> EvidenceCollectionResult:
    """Collect semgrep and lightweight static security signals as evidence."""
    result = EvidenceCollectionResult()
    for changed_file in _iter_python_post_images(diff_context):
        report = run_semgrep(
            diff_context.project_root / changed_file.path,
            ruleset=config.tools.semgrep_ruleset,
            deleted=changed_file.is_deleted,
        )
        result.warnings.extend(report.warnings)
        for item in report.findings:
            message = item.message or item.rule_id
            result.tool_evidence.append(
                ToolEvidence(
                    source="semgrep",
                    category="security",
                    file=changed_file.path,
                    line=item.line,
                    symbol=item.rule_id,
                    severity=_semgrep_severity(item.severity),
                    confidence="high",
                    message=message,
                    evidence=[item.rule_id, message],
                    raw_code=_lookup_source_line(changed_file, item.line),
                )
            )

        result.tool_evidence.extend(_security_pattern_evidence(changed_file))
    return result


def collect_bandit_evidence(
    diff_context: DiffContext,
    config: SentinelConfig,
) -> EvidenceCollectionResult:
    """Collect Bandit output as non-authoritative security evidence."""
    if not config.tools.bandit_enabled:
        return EvidenceCollectionResult()

    result = EvidenceCollectionResult()
    for changed_file in _iter_python_post_images(diff_context):
        report = run_bandit(
            diff_context.project_root / changed_file.path,
            deleted=changed_file.is_deleted,
        )
        result.warnings.extend(report.warnings)
        result.tool_evidence.extend(
            _bandit_issue_to_evidence(changed_file, issue)
            for issue in report.issues
        )
    return result


def collect_secret_evidence(diff_context: DiffContext) -> EvidenceCollectionResult:
    """Collect likely secret exposure matches from added diff lines."""
    report = scan_for_secrets(diff_context.raw_diff)
    return EvidenceCollectionResult(
        tool_evidence=[
            ToolEvidence(
                source="secret_scanner",
                category="secret_exposure",
                file="diff",
                line=item.line,
                symbol=item.secret_type,
                severity="critical",
                confidence="medium",
                message=f"Potential {item.secret_type} exposure in added diff line.",
                evidence=[item.preview],
                raw_code=item.preview,
            )
            for item in report.matches
        ],
        warnings=list(report.warnings),
    )


def collect_api_compat_evidence(diff_context: DiffContext) -> EvidenceCollectionResult:
    """Collect import, attribute, and call-signature compatibility evidence."""
    result = EvidenceCollectionResult()
    for changed_file in _iter_python_post_images(diff_context):
        code = changed_file.full_new_content or "\n".join(changed_file.additions)
        import_report = check_imports(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )
        signature_report = validate_function_signatures(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )
        attribute_report = check_attribute_access(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )

        result.warnings.extend(import_report.warnings)
        result.warnings.extend(signature_report.warnings)
        result.warnings.extend(attribute_report.warnings)

        for issue in import_report.missing_modules:
            result.tool_evidence.append(
                ToolEvidence(
                    source="import_checker",
                    category="hallucination",
                    file=changed_file.path,
                    line=issue.line,
                    symbol=issue.module,
                    severity="high",
                    confidence="medium",
                    message=f"Import `{issue.module}` could not be resolved in this environment.",
                    evidence=[issue.reason],
                    raw_code=_lookup_source_line(changed_file, issue.line),
                )
            )
        for problem in signature_report.problems:
            result.tool_evidence.append(
                ToolEvidence(
                    source="signature_checker",
                    category="api_compat",
                    file=changed_file.path,
                    line=problem.line,
                    symbol=problem.symbol,
                    severity="high",
                    confidence="medium",
                    message=problem.reason,
                    evidence=[item for item in (problem.symbol, problem.signature) if item],
                    raw_code=_lookup_source_line(changed_file, problem.line),
                )
            )
        for problem in attribute_report.problems:
            result.tool_evidence.append(
                ToolEvidence(
                    source="attribute_checker",
                    category="api_compat",
                    file=changed_file.path,
                    line=problem.line,
                    symbol=problem.symbol,
                    severity="high",
                    confidence="medium",
                    message=problem.reason,
                    evidence=[problem.symbol],
                    raw_code=_lookup_source_line(changed_file, problem.line),
                )
            )
    return result


def collect_test_evidence(
    diff_context: DiffContext,
    config: SentinelConfig,
) -> EvidenceCollectionResult:
    """Collect static test coverage signals for changed or newly added functions."""
    result = EvidenceCollectionResult()
    changed_functions = _changed_function_locations(diff_context.changed_files)
    changed_function_names = set(changed_functions)
    changed_function_names.update(
        item.name for item in extract_new_functions(diff_context.raw_diff)
    )

    if changed_function_names:
        coverage_map = find_existing_tests(
            diff_context.project_root,
            sorted(changed_function_names),
        )
        signal_by_symbol: dict[str, TestSignal] = {}
        for function_name in sorted(changed_function_names):
            existing_tests = coverage_map.covered.get(function_name, [])
            missing_scenarios = []
            if not existing_tests:
                missing_scenarios.append("No existing tests reference this changed function.")
            signal_by_symbol[function_name] = TestSignal(
                symbol=function_name,
                file=changed_functions.get(function_name),
                existing_tests=existing_tests,
                missing_scenarios=missing_scenarios,
            )

        for changed_file in _iter_python_post_images(diff_context):
            error_path_signal = assess_error_path_test_gap(changed_file, coverage_map)
            if not error_path_signal.eligible:
                continue
            for function_name in error_path_signal.function_names:
                signal = signal_by_symbol.setdefault(
                    function_name,
                    TestSignal(symbol=function_name, file=changed_file.path),
                )
                scenario = "Changed public error-path behavior lacks obvious targeted tests."
                if scenario not in signal.missing_scenarios:
                    signal.missing_scenarios.append(scenario)
                for evidence_line in error_path_signal.evidence:
                    if evidence_line not in signal.weak_assertions:
                        signal.weak_assertions.append(evidence_line)

        result.test_signals.extend(signal_by_symbol.values())

    if config.tools.coverage_run_enabled:
        coverage_report = run_coverage_check(diff_context.project_root)
        result.warnings.extend(coverage_report.warnings)
        if coverage_report.executed:
            message = coverage_report.summary or "Coverage executed."
            result.tool_evidence.append(
                ToolEvidence(
                    source="pytest",
                    category="test",
                    severity="info",
                    confidence="medium",
                    message=message,
                    evidence=[message],
                )
            )

    return result


def _iter_python_post_images(diff_context: DiffContext) -> list[ChangedFile]:
    return [
        changed_file
        for changed_file in diff_context.changed_files
        if changed_file.is_python and changed_file.has_post_image
    ]


def _pylint_message_to_evidence(changed_file: ChangedFile, message: LintMessage) -> ToolEvidence:
    evidence = [item for item in (message.message_id, message.symbol) if item]
    source_line = _lookup_source_line(changed_file, message.line)
    if source_line:
        evidence.append(source_line)
    return ToolEvidence(
        source="pylint",
        category="pylint_logic",
        file=changed_file.path,
        line=message.line,
        symbol=message.symbol,
        severity=_pylint_severity(message.message_id),
        confidence="medium",
        message=message.message or message.symbol or message.message_id,
        evidence=evidence,
        raw_code=source_line or None,
    )


def _ruff_message_to_evidence(changed_file: ChangedFile, message: RuffMessage) -> ToolEvidence:
    evidence = [item for item in (message.code, message.message) if item]
    source_line = _lookup_source_line(changed_file, message.line)
    if source_line:
        evidence.append(source_line)
    return ToolEvidence(
        source="ruff",
        category="lint",
        file=changed_file.path,
        line=message.line,
        symbol=message.code,
        severity=_ruff_severity(message.code),
        confidence="high",
        message=message.message or message.code,
        evidence=evidence,
        raw_code=source_line or None,
        url=message.url,
    )


def _bandit_issue_to_evidence(changed_file: ChangedFile, issue: BanditIssue) -> ToolEvidence:
    raw_code = (issue.code or "").strip() or _lookup_source_line(changed_file, issue.line)
    evidence = [
        item
        for item in (
            issue.test_id,
            issue.test_name,
            issue.issue_text,
            raw_code,
        )
        if item
    ]
    return ToolEvidence(
        source="bandit",
        category="security",
        file=changed_file.path,
        line=issue.line,
        symbol=issue.test_id,
        severity=_bandit_severity(issue.severity),
        confidence=_bandit_confidence(issue.confidence),
        message=issue.issue_text or issue.test_name or issue.test_id,
        evidence=evidence,
        raw_code=raw_code or None,
        url=issue.more_info,
    )


def _security_pattern_evidence(changed_file: ChangedFile) -> list[ToolEvidence]:
    evidence: list[ToolEvidence] = []
    for line_number, line in zip(changed_file.added_line_numbers, changed_file.additions):
        stripped = line.strip()
        if "eval(" in line or "pickle.loads(" in line:
            evidence.append(
                ToolEvidence(
                    source="security_static",
                    category="security",
                    file=changed_file.path,
                    line=line_number,
                    symbol="unsafe_runtime_execution",
                    severity="critical",
                    confidence="medium",
                    message="Suspicious use of eval/pickle on a new code path.",
                    evidence=[stripped],
                    raw_code=stripped,
                )
            )
        has_direct_interpolation = (
            "%" in line or "f\"" in line or "f'" in line or "format(" in line
        )
        if "SELECT " in line and has_direct_interpolation:
            evidence.append(
                ToolEvidence(
                    source="security_static",
                    category="security",
                    file=changed_file.path,
                    line=line_number,
                    symbol="possible_sql_injection",
                    severity="critical",
                    confidence="medium",
                    message="SQL query construction appears to interpolate input directly.",
                    evidence=[stripped],
                    raw_code=stripped,
                )
            )
    return evidence


def _changed_function_locations(changed_files: list[ChangedFile]) -> dict[str, str]:
    locations: dict[str, str] = {}
    for changed_file in changed_files:
        if (
            not changed_file.is_python
            or changed_file.is_deleted
            or not changed_file.full_new_content
        ):
            continue
        try:
            tree = ast.parse(changed_file.full_new_content)
        except SyntaxError:
            continue
        changed_lines = set(changed_file.added_line_numbers)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            end_lineno = getattr(node, "end_lineno", node.lineno)
            if any(node.lineno <= line <= end_lineno for line in changed_lines):
                locations.setdefault(node.name, changed_file.path)
    return locations


def _lookup_source_line(changed_file: ChangedFile, line_number: int | None) -> str:
    if line_number is None:
        return ""
    for added_line_number, line in zip(changed_file.added_line_numbers, changed_file.additions):
        if added_line_number == line_number:
            return line.strip()
    if not changed_file.full_new_content:
        return ""
    lines = changed_file.full_new_content.splitlines()
    if line_number <= 0 or line_number > len(lines):
        return ""
    return lines[line_number - 1].strip()


def _pylint_severity(message_id: str) -> EvidenceSeverity:
    if message_id.startswith("E"):
        return "medium"
    if message_id.startswith("W"):
        return "low"
    return "info"


def _ruff_severity(code: str) -> EvidenceSeverity:
    if code in {"E999", "F821", "F822", "F823"}:
        return "medium"
    return "low"


def _semgrep_severity(raw: str) -> EvidenceSeverity:
    normalized = raw.upper()
    if normalized == "CRITICAL":
        return "critical"
    if normalized == "ERROR":
        return "high"
    if normalized in {"WARNING", "MEDIUM"}:
        return "medium"
    if normalized == "INFO":
        return "info"
    return "low"


def _bandit_severity(raw: str) -> EvidenceSeverity:
    normalized = raw.upper()
    if normalized == "HIGH":
        return "high"
    if normalized == "MEDIUM":
        return "medium"
    if normalized == "LOW":
        return "low"
    return "info"


def _bandit_confidence(raw: str) -> EvidenceConfidence:
    normalized = raw.lower()
    if normalized == "high":
        return "high"
    if normalized == "low":
        return "low"
    return "medium"
