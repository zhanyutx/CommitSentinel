from __future__ import annotations

from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.graph.nodes.verdict import apply_overrides_to_findings, build_verdict, visible_indexed_issues
from commitsentinel.models.findings import (
    AllFindings,
    ConsistencyFindings,
    LogicFindings,
    Override,
    SecretLeak,
    SecurityFindings,
    Severity,
    TestCoverageFindings as CoverageFindings,
    Vulnerability,
)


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
