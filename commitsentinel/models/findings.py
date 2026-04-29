"""Shared review and findings schemas."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _normalize_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        return [value]
    return [str(value)]


class Severity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class Issue(BaseModel):
    file: str
    line: int | None = None
    category: str
    description: str
    severity: Severity
    agent: str
    evidence: list[str] = Field(default_factory=list)
    related_agents: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "medium"
    source: Literal["deterministic", "tool", "llm", "hybrid"] = "llm"
    evidence_type: list[str] = Field(default_factory=list)
    suggested_fix: str | None = None
    suggested_tests: list[str] = Field(default_factory=list)
    uncertainty: str | None = None

    @field_validator("evidence", "related_agents", "evidence_type", "suggested_tests", mode="before")
    @classmethod
    def normalize_string_lists(cls, value: Any) -> list[str]:
        return _normalize_string_list(value)


class Override(BaseModel):
    action: Literal["dismiss", "add_context"]
    target_agent: str | None = None
    target_issue_index: int | None = None
    context_note: str | None = None


class HallucinatedCall(BaseModel):
    file: str
    line: int | None = None
    symbol: str
    reason: str
    suggested_signature: str | None = None


class Vulnerability(BaseModel):
    file: str
    line: int | None = None
    title: str
    description: str
    severity: Severity
    evidence: list[str] = Field(default_factory=list)


class SecretLeak(BaseModel):
    file: str
    line: int | None = None
    secret_type: str
    preview: str


class FindingsBase(BaseModel):
    confidence: float = 0.0
    summary: str = ""
    warnings: list[str] = Field(default_factory=list)

    def flatten_issues(self) -> list[Issue]:
        return []


class LogicFindings(FindingsBase):
    issues: list[Issue] = Field(default_factory=list)

    def flatten_issues(self) -> list[Issue]:
        return list(self.issues)


class HallucinationFindings(FindingsBase):
    hallucinated_apis: list[HallucinatedCall] = Field(default_factory=list)
    suspicious_patterns: list[Issue] = Field(default_factory=list)

    def flatten_issues(self) -> list[Issue]:
        issues = list(self.suspicious_patterns)
        issues.extend(
            Issue(
                file=item.file,
                line=item.line,
                category="hallucinated_api",
                description=f"{item.symbol}: {item.reason}",
                severity=Severity.HIGH,
                agent="hallucination_hunter",
                evidence=[item.suggested_signature] if item.suggested_signature else [],
            )
            for item in self.hallucinated_apis
        )
        return issues


class SecurityFindings(FindingsBase):
    vulnerabilities: list[Vulnerability] = Field(default_factory=list)
    secrets_detected: list[SecretLeak] = Field(default_factory=list)

    def flatten_issues(self) -> list[Issue]:
        issues = [
            Issue(
                file=item.file,
                line=item.line,
                category="security_vulnerability",
                description=f"{item.title}: {item.description}",
                severity=item.severity,
                agent="security_scanner",
                evidence=item.evidence,
            )
            for item in self.vulnerabilities
        ]
        issues.extend(
            Issue(
                file=item.file,
                line=item.line,
                category="secret_detected",
                description=f"Potential {item.secret_type} exposure: {item.preview}",
                severity=Severity.CRITICAL,
                agent="security_scanner",
            )
            for item in self.secrets_detected
        )
        return issues


def _normalize_issue_payload(item: Any, *, agent: str, category: str) -> Any:
    if not isinstance(item, dict):
        return item
    description = item.get("description") or item.get("message") or item.get("reason")
    if not isinstance(description, str) or not description.strip():
        return item
    normalized = dict(item)
    normalized.setdefault("file", "unknown")
    normalized.setdefault("line", None)
    normalized.setdefault("category", category)
    normalized["description"] = description
    normalized.setdefault("severity", Severity.LOW)
    normalized["agent"] = agent
    normalized["evidence"] = _normalize_string_list(normalized.get("evidence"))
    normalized["evidence_type"] = _normalize_string_list(normalized.get("evidence_type"))
    normalized["suggested_tests"] = _normalize_string_list(normalized.get("suggested_tests"))
    return normalized


class ConsistencyFindings(FindingsBase):
    style_violations: list[Issue] = Field(default_factory=list)
    pattern_conflicts: list[Issue] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_llm_issue_shorthand(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        for key, category in (
            ("style_violations", "style_violation"),
            ("pattern_conflicts", "pattern_conflict"),
        ):
            items = normalized.get(key)
            if isinstance(items, list):
                normalized[key] = [
                    _normalize_issue_payload(item, agent="consistency_checker", category=category)
                    for item in items
                ]
        return normalized

    def flatten_issues(self) -> list[Issue]:
        return [*self.style_violations, *self.pattern_conflicts]


def _normalize_test_coverage_issue_payload(item: Any) -> Any:
    if not isinstance(item, dict):
        return item

    description = item.get("description")
    if not isinstance(description, str) or not description.strip():
        return item

    normalized = dict(item)
    normalized.setdefault("file", "tests")
    normalized.setdefault("line", None)
    normalized.setdefault("category", "missing_test")
    normalized.setdefault("severity", Severity.MEDIUM)
    normalized["agent"] = "test_coverage_assessor"
    normalized["evidence"] = _normalize_string_list(normalized.get("evidence"))
    normalized["evidence_type"] = _normalize_string_list(normalized.get("evidence_type"))
    normalized["suggested_tests"] = _normalize_string_list(normalized.get("suggested_tests"))
    return normalized


class TestCoverageFindings(FindingsBase):
    untested_functions: list[str] = Field(default_factory=list)
    missing_edge_case_tests: list[Issue] = Field(default_factory=list)
    coverage_delta_estimate: str = ""

    @model_validator(mode="before")
    @classmethod
    def normalize_llm_edge_case_issue_shorthand(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        items = data.get("missing_edge_case_tests")
        if not isinstance(items, list):
            return data

        normalized_items = [_normalize_test_coverage_issue_payload(item) for item in items]
        if normalized_items == items:
            return data
        return {**data, "missing_edge_case_tests": normalized_items}

    def flatten_issues(self) -> list[Issue]:
        issues = list(self.missing_edge_case_tests)
        issues.extend(
            Issue(
                file="tests",
                line=None,
                category="missing_test",
                description=f"No tests found for `{name}`.",
                severity=Severity.MEDIUM,
                agent="test_coverage_assessor",
            )
            for name in self.untested_functions
        )
        return issues


class AllFindings(BaseModel):
    logic_findings: LogicFindings | None = None
    hallucination_findings: HallucinationFindings | None = None
    security_findings: SecurityFindings | None = None
    consistency_findings: ConsistencyFindings | None = None
    test_coverage_findings: TestCoverageFindings | None = None

    def flatten_issues(self) -> list[Issue]:
        issues: list[Issue] = []
        for item in (
            self.logic_findings,
            self.hallucination_findings,
            self.security_findings,
            self.consistency_findings,
            self.test_coverage_findings,
        ):
            if item is not None:
                issues.extend(item.flatten_issues())
        return issues
