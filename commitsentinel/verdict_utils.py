"""Helpers for classifying, grouping, and interpreting verdict findings."""

from __future__ import annotations

import re

from commitsentinel.models.findings import AllFindings, Issue, Severity

PrioritySection = str

PRIORITY_SECTION_ORDER: tuple[PrioritySection, ...] = (
    "root_cause",
    "behavioral_regression",
    "missing_tests",
    "consistency",
)

PRIORITY_SECTION_TITLES: dict[PrioritySection, str] = {
    "root_cause": "Root Causes / Blocking Issues",
    "behavioral_regression": "Behavioral Regressions / Contract Changes",
    "missing_tests": "Missing Tests / Coverage Gaps",
    "consistency": "Consistency / Other Notes",
}

_CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_\.]*\([^()\n]{0,120}\))")
_BACKTICK_RE = re.compile(r"`([^`]{1,120})`")


def classify_issue_family(issue: Issue) -> str:
    text = _issue_text(issue)

    if issue.agent == "test_coverage_assessor" or issue.category in {
        "missing_test",
        "missing_error_path_test",
    }:
        return "missing_test"
    if any(token in text for token in ("eval(", "eval-used", "pickle.loads(", "arbitrary code execution")):
        return "unsafe_dynamic_execution"
    if "sql" in text and "injection" in text:
        return "sql_injection"
    if issue.category == "secret_detected" or any(token in text for token in ("secret", "credential", "api_key")):
        return "secret_exposure"
    if issue.agent == "security_scanner" or issue.category == "security_vulnerability":
        return "security_vulnerability"
    if issue.category in {"hallucinated_api", "missing_import"} or any(
        token in text for token in ("missing_import", "signature", "attribute", "runtime", "module")
    ):
        return "runtime_api_mismatch"
    if issue.category in {"input_validation_regression", "missing_error_handling"} or any(
        token in text for token in ("validation", "reject", "invalid input", "negative quantity", "abs(")
    ):
        return "input_validation"
    if issue.category in {"naming_style", "class_style", "logging_pattern"} or issue.agent == "consistency_checker":
        return "consistency"
    return _normalize_label(issue.category or issue.agent)


def classify_issue_section(issue: Issue) -> PrioritySection:
    family = classify_issue_family(issue)
    if family in {
        "unsafe_dynamic_execution",
        "sql_injection",
        "secret_exposure",
        "runtime_api_mismatch",
        "security_vulnerability",
    }:
        return "root_cause"
    if family in {"input_validation"} or issue.agent == "logic_auditor":
        return "behavioral_regression"
    if family == "missing_test":
        return "missing_tests"
    return "consistency"


def extract_issue_anchor(issue: Issue) -> str:
    for candidate in [*issue.evidence, issue.description]:
        if not candidate:
            continue
        for pattern in (_CALL_RE, _BACKTICK_RE):
            match = pattern.search(candidate)
            if match:
                return match.group(1).strip()
        stripped = candidate.strip()
        if "(" in stripped and ")" in stripped:
            return stripped
    return ""


def is_security_family(family: str) -> bool:
    return family in {"unsafe_dynamic_execution", "sql_injection", "secret_exposure", "security_vulnerability"}


def has_security_justification(issue: Issue) -> bool:
    text = _issue_text(issue)
    if issue.agent == "security_scanner":
        return True
    if issue.agent == "logic_auditor":
        return bool(issue.evidence) or any(
            token in text for token in ("validation", "guard", "exception", "control flow", "eval-used")
        )
    if issue.agent == "hallucination_hunter":
        return any(token in text for token in ("import", "signature", "attribute", "runtime"))
    if issue.agent == "consistency_checker":
        return any(token in text for token in ("naming", "style", "logging", "convention"))
    return bool(issue.evidence)


def issue_severity_order(severity: Severity) -> int:
    return {
        Severity.CRITICAL: 0,
        Severity.HIGH: 1,
        Severity.MEDIUM: 2,
        Severity.LOW: 3,
        Severity.INFO: 4,
    }[severity]


def group_priority_findings(issues: list[Issue]) -> list[tuple[str, list[Issue]]]:
    grouped: dict[str, list[Issue]] = {section: [] for section in PRIORITY_SECTION_ORDER}
    for issue in issues:
        grouped[classify_issue_section(issue)].append(issue)
    return [(section, grouped[section]) for section in PRIORITY_SECTION_ORDER if grouped[section]]


def findings_warnings(findings: AllFindings) -> list[str]:
    warnings: list[str] = []
    for item in (
        findings.logic_findings,
        findings.hallucination_findings,
        findings.security_findings,
        findings.consistency_findings,
        findings.test_coverage_findings,
    ):
        if item is not None:
            warnings.extend(item.warnings)
    return warnings


def _issue_text(issue: Issue) -> str:
    return " ".join([issue.category, issue.description, *issue.evidence]).lower()


def _normalize_label(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "issue"
