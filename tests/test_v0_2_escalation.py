from __future__ import annotations

from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.graph.nodes.escalation import (
    TRIGGER_CALLSITE_IMPACTS,
    TRIGGER_CONTRACT_BEHAVIOR_CHANGE,
    TRIGGER_MULTI_FILE_PYTHON_CHANGE,
    TRIGGER_MULTI_REVIEWER_ANCHOR,
    TRIGGER_UNCERTAIN_HIGH_SEVERITY,
    determine_escalation,
)
from commitsentinel.graph.nodes.verdict import build_verdict
from commitsentinel.models.escalation import EscalationDecision, STAGE2_PENDING_REASON
from commitsentinel.models.evidence import BehaviorChange, CallsiteImpact, EvidenceBundle
from commitsentinel.models.findings import (
    AllFindings,
    ConsistencyFindings,
    Issue,
    LogicFindings,
    Severity,
)
from commitsentinel.report.markdown_formatter import format_markdown
from commitsentinel.report.rich_formatter import export_rich_text


def test_style_only_low_consistency_finding_does_not_escalate() -> None:
    findings = AllFindings(
        consistency_findings=ConsistencyFindings(
            style_violations=[
                Issue(
                    file="app/service.py",
                    line=10,
                    category="style_violation",
                    description="Line is too long.",
                    severity=Severity.LOW,
                    agent="consistency_checker",
                )
            ]
        )
    )

    decision = determine_escalation(
        EvidenceBundle(changed_files=["app/service.py"]),
        findings,
        DEFAULT_CONFIG,
    )

    assert decision.should_escalate is False
    assert decision.reason == "only_low_info_consistency_style_findings"
    assert decision.triggers == []


def test_high_or_critical_finding_below_high_confidence_escalates() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                Issue(
                    file="app/service.py",
                    line=42,
                    category="input_validation_regression",
                    description="Validation now accepts invalid transfer amounts.",
                    severity=Severity.HIGH,
                    agent="logic_auditor",
                    confidence="medium",
                )
            ]
        )
    )

    decision = determine_escalation(
        EvidenceBundle(changed_files=["app/service.py"]),
        findings,
        DEFAULT_CONFIG,
    )

    assert decision.should_escalate is True
    assert decision.triggers == [TRIGGER_UNCERTAIN_HIGH_SEVERITY]
    assert decision.focus_files == ["app/service.py"]


def test_multiple_reviewers_on_same_anchor_escalates() -> None:
    findings = AllFindings(
        logic_findings=LogicFindings(
            issues=[
                Issue(
                    file="app/pricing.py",
                    line=24,
                    category="logic",
                    description="`apply_discount` changed validation behavior.",
                    severity=Severity.MEDIUM,
                    agent="logic_auditor",
                )
            ]
        ),
        consistency_findings=ConsistencyFindings(
            pattern_conflicts=[
                Issue(
                    file="app/pricing.py",
                    line=24,
                    category="pattern_conflict",
                    description="`apply_discount` no longer matches validation conventions.",
                    severity=Severity.MEDIUM,
                    agent="consistency_checker",
                )
            ]
        ),
    )

    decision = determine_escalation(
        EvidenceBundle(changed_files=["app/pricing.py"]),
        findings,
        DEFAULT_CONFIG,
    )

    assert decision.should_escalate is True
    assert decision.triggers == [TRIGGER_MULTI_REVIEWER_ANCHOR]
    assert decision.focus_files == ["app/pricing.py"]
    assert decision.focus_symbols == ["apply_discount"]


def test_three_or_more_production_python_files_escalates() -> None:
    bundle = EvidenceBundle(
        changed_files=[
            "app/a.py",
            "app/b.py",
            "app/c.py",
            "tests/test_a.py",
            "README.md",
        ]
    )

    decision = determine_escalation(bundle, AllFindings(), DEFAULT_CONFIG)

    assert decision.should_escalate is True
    assert decision.triggers == [TRIGGER_MULTI_FILE_PYTHON_CHANGE]
    assert decision.focus_files == ["app/a.py", "app/b.py", "app/c.py"]


def test_contract_behavior_changes_escalate() -> None:
    for change_type in ("public_api", "signature", "exception", "return", "validation"):
        bundle = EvidenceBundle(
            behavior_changes=[
                BehaviorChange(
                    file="app/service.py",
                    symbol="submit_transfer",
                    change_type=f"{change_type}_changed",
                )
            ]
        )

        decision = determine_escalation(bundle, AllFindings(), DEFAULT_CONFIG)

        assert decision.should_escalate is True
        assert decision.triggers == [TRIGGER_CONTRACT_BEHAVIOR_CHANGE]
        assert decision.focus_files == ["app/service.py"]
        assert decision.focus_symbols == ["submit_transfer"]


def test_callsite_impacts_escalate() -> None:
    bundle = EvidenceBundle(
        callsite_impacts=[
            CallsiteImpact(
                changed_symbol="calculate_total",
                caller_file="app/orders.py",
                caller_line=88,
                usage="calculate_total(order)",
            )
        ]
    )

    decision = determine_escalation(bundle, AllFindings(), DEFAULT_CONFIG)

    assert decision.should_escalate is True
    assert decision.triggers == [TRIGGER_CALLSITE_IMPACTS]
    assert decision.focus_files == ["app/orders.py"]
    assert decision.focus_symbols == ["calculate_total"]


def test_report_exposes_stage2_pending_state_and_escalation_triggers() -> None:
    decision = EscalationDecision(
        should_escalate=True,
        reason="1 callsite impact requires caller-aware review.",
        focus_files=["app/orders.py"],
        focus_symbols=["calculate_total"],
        triggers=[TRIGGER_CALLSITE_IMPACTS],
    )

    report = build_verdict(
        AllFindings(),
        config=DEFAULT_CONFIG,
        overrides=[],
        engine="langgraph",
        escalation_decision=decision,
    )

    assert report.stage2_ran is False
    assert report.stage2_reason == STAGE2_PENDING_REASON
    assert report.escalation_triggers == [TRIGGER_CALLSITE_IMPACTS]

    markdown = format_markdown(report)
    assert "stage2_ran=False" in markdown
    assert f"stage2_reason={STAGE2_PENDING_REASON}" in markdown
    assert f"triggers={TRIGGER_CALLSITE_IMPACTS}" in markdown

    rich_text = export_rich_text(report)
    assert "Stage 2 Ran" in rich_text
    assert "False" in rich_text
    assert STAGE2_PENDING_REASON in rich_text
    assert TRIGGER_CALLSITE_IMPACTS in rich_text
