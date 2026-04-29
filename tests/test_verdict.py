from __future__ import annotations

import json

from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.graph.nodes.verdict import apply_overrides_to_findings, build_verdict, visible_indexed_issues
from commitsentinel.models.findings import (
    AllFindings,
    ConsistencyFindings,
    Issue,
    LogicFindings,
    Override,
    SecretLeak,
    SecurityFindings,
    Severity,
    TestCoverageFindings as CoverageFindings,
    Vulnerability,
)
from commitsentinel.report.json_formatter import format_json
from commitsentinel.report.markdown_formatter import format_markdown
from commitsentinel.report.rich_formatter import export_rich_text


def _legacy_issue() -> Issue:
    return Issue(
        file="service.py",
        line=12,
        category="logic",
        description="Legacy issue construction still works.",
        severity=Severity.MEDIUM,
        agent="logic_auditor",
    )


def test_issue_legacy_constructor_defaults_provenance() -> None:
    issue = _legacy_issue()

    assert issue.confidence == "medium"
    assert issue.source == "llm"
    assert issue.evidence_type == []
    assert issue.suggested_fix is None
    assert issue.suggested_tests == []
    assert issue.uncertainty is None


def test_issue_supports_provenance_fields_and_normalizes_lists() -> None:
    issue = Issue(
        file="service.py",
        line=12,
        category="logic",
        description="New provenance fields are accepted.",
        severity=Severity.HIGH,
        agent="logic_auditor",
        confidence="high",
        source="tool",
        evidence_type="static_analysis",
        suggested_fix="Restore validation.",
        suggested_tests="tests/test_service.py::test_rejects_invalid_input",
        uncertainty="Only the added line was inspected.",
    )

    assert issue.confidence == "high"
    assert issue.source == "tool"
    assert issue.evidence_type == ["static_analysis"]
    assert issue.suggested_fix == "Restore validation."
    assert issue.suggested_tests == ["tests/test_service.py::test_rejects_invalid_input"]
    assert issue.uncertainty == "Only the added line was inspected."

    none_lists = Issue(
        file="service.py",
        category="logic",
        description="None list inputs are normalized.",
        severity=Severity.LOW,
        agent="logic_auditor",
        evidence_type=None,
        suggested_tests=None,
    )
    assert none_lists.evidence_type == []
    assert none_lists.suggested_tests == []


def test_build_verdict_applies_dismissals_and_context_notes() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                {
                    "file": "service.py",
                    "line": 12,
                    "category": "missing_error_handling",
                    "description": "Branch lacks exception handling.",
                    "severity": Severity.MEDIUM,
                    "agent": "logic_auditor",
                }
            ],
            confidence=0.6,
            summary="Logic issue found.",
        ),
        security_findings=SecurityFindings(
            secrets_detected=[
                SecretLeak(
                    file="diff",
                    line=5,
                    secret_type="api_key",
                    preview='api_key = "supersecret12345"',
                )
            ],
            confidence=0.9,
            summary="Secret exposure found.",
        ),
    )
    config = DEFAULT_CONFIG.model_copy(
        update={
            "review": DEFAULT_CONFIG.review.model_copy(update={"verdict_threshold": 3.5}),
        }
    )

    without_overrides = build_verdict(findings, config=config, overrides=[], engine="langgraph")
    with_overrides = build_verdict(
        findings,
        config=config,
        overrides=[
            Override(action="dismiss", target_agent="security_scanner", target_issue_index=0),
            Override(action="add_context", context_note="The secret is a fake fixture value."),
        ],
        engine="langgraph",
    )

    assert without_overrides.review_passed is False
    assert with_overrides.review_passed is True
    assert with_overrides.overall_score < without_overrides.overall_score
    assert with_overrides.human_context == ["The secret is a fake fixture value."]
    assert with_overrides.analysis_notes == []
    assert all(issue.agent != "security_scanner" for issue in with_overrides.priority_findings)


def test_build_verdict_clusters_root_causes_and_generates_specific_actions() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                {
                    "file": "shopcalc/pricing.py",
                    "line": 24,
                    "category": "pylint_logic",
                    "description": "Use of eval",
                    "severity": Severity.LOW,
                    "agent": "logic_auditor",
                    "evidence": ["W0123", "eval-used", "eval(percent)"],
                },
                {
                    "file": "shopcalc/pricing.py",
                    "line": 12,
                    "category": "input_validation_regression",
                    "description": (
                        "Input `quantity` is now normalized with `quantity = abs(quantity)` instead of "
                        "failing fast on invalid values."
                    ),
                    "severity": Severity.HIGH,
                    "agent": "logic_auditor",
                    "evidence": ["quantity = abs(quantity)"],
                },
            ]
        ),
        security_findings=SecurityFindings(
            vulnerabilities=[
                Vulnerability(
                    file="shopcalc/pricing.py",
                    line=24,
                    title="unsafe_runtime_execution",
                    description="Suspicious use of eval/pickle on new code path.",
                    severity=Severity.CRITICAL,
                    evidence=["eval(percent)"],
                )
            ]
        ),
        consistency_findings=ConsistencyFindings(
            pattern_conflicts=[
                {
                    "file": "shopcalc/pricing.py",
                    "line": 24,
                    "category": "consistency_note",
                    "description": "Possible arbitrary code execution via eval.",
                    "severity": Severity.HIGH,
                    "agent": "consistency_checker",
                }
            ]
        ),
        test_coverage_findings=CoverageFindings(
            missing_edge_case_tests=[
                {
                    "file": "shopcalc/pricing.py",
                    "line": 24,
                    "category": "missing_error_path_test",
                    "description": "New error-handling or exception path was added without obvious targeted tests.",
                    "severity": Severity.MEDIUM,
                    "agent": "test_coverage_assessor",
                }
            ],
            warnings=[
                "Existing tests in tests/test_pricing.py expect `apply_discount` to reject percentages outside `0 <= percent <= 100`.",
                "Existing tests in tests/test_pricing.py expect `calculate_total` to reject negative quantity inputs.",
            ],
        ),
    )

    verdict = build_verdict(findings, config=DEFAULT_CONFIG, overrides=[], engine="langgraph")

    assert len(verdict.priority_findings) == 3
    assert verdict.priority_findings[0].agent == "security_scanner"
    assert verdict.priority_findings[0].related_agents == ["logic_auditor"]
    assert "eval(percent)" in verdict.priority_findings[0].evidence
    assert all("consistency_checker" not in issue.related_agents for issue in verdict.priority_findings)
    assert verdict.priority_findings[1].description.startswith("Input `quantity` is now normalized")
    assert verdict.priority_findings[2].agent == "test_coverage_assessor"
    assert any(action.startswith("Remove `eval(percent)`") for action in verdict.recommended_actions)
    assert "Restore `0 <= percent <= 100` validation before applying the discount." in verdict.recommended_actions
    assert "Restore fail-fast handling for negative quantities instead of silently normalizing them." in verdict.recommended_actions
    assert all("rotate the exposed credential" not in action for action in verdict.recommended_actions)


def test_build_verdict_cluster_merge_combines_provenance() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                Issue(
                    file="shopcalc/pricing.py",
                    line=24,
                    category="security_vulnerability",
                    description="Unsafe dynamic execution through eval.",
                    severity=Severity.CRITICAL,
                    agent="security_scanner",
                    evidence=["eval(percent)"],
                    confidence="high",
                    source="tool",
                    evidence_type=["static_analysis", "diff"],
                    suggested_fix="Remove eval and parse the percentage explicitly.",
                    suggested_tests=["tests/test_pricing.py::test_rejects_executable_percent"],
                    uncertainty="Tool evidence identifies eval usage but not all callers.",
                ),
                Issue(
                    file="shopcalc/pricing.py",
                    line=25,
                    category="pylint_logic",
                    description="Use of eval.",
                    severity=Severity.LOW,
                    agent="logic_auditor",
                    evidence=["eval(percent)"],
                    confidence="low",
                    source="llm",
                    evidence_type=["diff", "review_reasoning"],
                    suggested_fix="Replace eval with int parsing after bounds checks.",
                    suggested_tests=[
                        "tests/test_pricing.py::test_rejects_executable_percent",
                        "tests/test_pricing.py::test_bounds_checked",
                    ],
                    uncertainty="LLM reasoning was based on the changed hunk only.",
                ),
            ]
        )
    )

    verdict = build_verdict(findings, config=DEFAULT_CONFIG, overrides=[], engine="langgraph")

    assert len(verdict.priority_findings) == 1
    issue = verdict.priority_findings[0]
    assert issue.confidence == "high"
    assert issue.source == "hybrid"
    assert issue.evidence_type == ["static_analysis", "diff", "review_reasoning"]
    assert issue.suggested_fix == "Remove eval and parse the percentage explicitly."
    assert issue.suggested_tests == [
        "tests/test_pricing.py::test_rejects_executable_percent",
        "tests/test_pricing.py::test_bounds_checked",
    ]
    assert issue.uncertainty == (
        "Tool evidence identifies eval usage but not all callers. | "
        "LLM reasoning was based on the changed hunk only."
    )


def test_report_formatters_include_provenance_fields() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                Issue(
                    file="shopcalc/pricing.py",
                    line=24,
                    category="security_vulnerability",
                    description="Unsafe dynamic execution through eval.",
                    severity=Severity.CRITICAL,
                    agent="security_scanner",
                    evidence=["eval(percent)"],
                    confidence="high",
                    source="tool",
                    evidence_type=["static_analysis"],
                    suggested_fix="Remove eval.",
                    suggested_tests=["tests/test_pricing.py::test_rejects_executable_percent"],
                    uncertainty="Tool evidence identifies eval usage but not all callers.",
                )
            ]
        )
    )
    report = build_verdict(findings, config=DEFAULT_CONFIG, overrides=[], engine="langgraph")

    json_data = json.loads(format_json(report))
    json_issue = json_data["priority_findings"][0]
    assert json_issue["confidence"] == "high"
    assert json_issue["source"] == "tool"
    assert json_issue["evidence_type"] == ["static_analysis"]
    assert json_issue["suggested_fix"] == "Remove eval."
    assert json_issue["suggested_tests"] == ["tests/test_pricing.py::test_rejects_executable_percent"]
    assert json_issue["uncertainty"] == "Tool evidence identifies eval usage but not all callers."

    markdown = format_markdown(report)
    assert "confidence=high" in markdown
    assert "source=tool" in markdown
    assert "evidence_type=static_analysis" in markdown
    assert "Suggested fix: Remove eval." in markdown
    assert "Suggested tests: tests/test_pricing.py::test_rejects_executable_percent" in markdown
    assert "Uncertainty: Tool evidence identifies eval usage but not all callers." in markdown

    rich_text = export_rich_text(report)
    assert "Confidence" in rich_text
    assert "Source" in rich_text
    assert "high" in rich_text
    assert "tool" in rich_text
    assert "Fix: Remove eval." in rich_text


def test_build_verdict_splits_tooling_warnings_from_analysis_notes() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[],
            warnings=[
                "pylint returned findings with exit code 20.",
                "Moved 2 low-signal pylint findings in tests/test_pricing.py to analysis notes because test-only docstring/fixture style noise should not crowd logic review (missing-module-docstring, redefined-outer-name).",
            ],
        ),
        test_coverage_findings=CoverageFindings(
            warnings=["Existing tests in tests/test_pricing.py expect `apply_discount` to raise `ValueError` on invalid input."]
        ),
    )
    config = DEFAULT_CONFIG.model_copy(
        update={
            "review": DEFAULT_CONFIG.review.model_copy(update={"parallel_agents": False}),
        }
    )

    verdict = build_verdict(findings, config=config, overrides=[], engine="langgraph")

    assert "pylint returned findings with exit code 20." in verdict.tooling_warnings
    assert any("CommitSentinel only supports the native LangGraph engine" in warning for warning in verdict.tooling_warnings)
    assert verdict.analysis_notes == [
        "Moved 2 low-signal pylint findings in tests/test_pricing.py to analysis notes because test-only docstring/fixture style noise should not crowd logic review (missing-module-docstring, redefined-outer-name).",
        "Existing tests in tests/test_pricing.py expect `apply_discount` to raise `ValueError` on invalid input."
    ]


def test_visible_indexed_issues_preserve_stable_targets_across_dismissals() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                {
                    "file": "service.py",
                    "line": 10,
                    "category": "issue_a",
                    "description": "A",
                    "severity": Severity.MEDIUM,
                    "agent": "logic_auditor",
                },
                {
                    "file": "service.py",
                    "line": 11,
                    "category": "issue_b",
                    "description": "B",
                    "severity": Severity.MEDIUM,
                    "agent": "logic_auditor",
                },
            ]
        )
    )
    overrides = [Override(action="dismiss", target_agent="logic_auditor", target_issue_index=0)]

    visible = visible_indexed_issues(findings, overrides)
    filtered = apply_overrides_to_findings(findings, overrides)

    assert len(visible) == 1
    assert visible[0].target_issue_index == 1
    assert filtered.logic_findings is not None
    assert [issue.description for issue in filtered.logic_findings.issues] == ["B"]
