"""Shared review and findings schemas."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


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


class ConsistencyFindings(FindingsBase):
    style_violations: list[Issue] = Field(default_factory=list)
    pattern_conflicts: list[Issue] = Field(default_factory=list)

    def flatten_issues(self) -> list[Issue]:
        return [*self.style_violations, *self.pattern_conflicts]


class TestCoverageFindings(FindingsBase):
    untested_functions: list[str] = Field(default_factory=list)
    missing_edge_case_tests: list[Issue] = Field(default_factory=list)
    coverage_delta_estimate: str = ""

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
