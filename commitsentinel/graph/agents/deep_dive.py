"""Bounded Stage 2 deep-dive agent."""

from __future__ import annotations

from commitsentinel.graph.agents.base import invoke_structured_model, merge_warning_lists
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.prompts import build_deep_dive_prompt
from commitsentinel.models.deep_dive import DeepDiveFindings
from commitsentinel.models.escalation import EscalationDecision
from commitsentinel.models.findings import AllFindings, Issue


NO_LLM_WARNING = "Deep-Dive skipped structured LLM review because no live LLM client is configured."


def run_deep_dive(
    review_inputs: ReviewInputs,
    stage1_findings: AllFindings,
    escalation_decision: EscalationDecision,
) -> DeepDiveFindings:
    """Run bounded Stage 2 review over supplied evidence and diff context only."""
    if review_inputs.llm is None:
        return DeepDiveFindings(
            focus_files=escalation_decision.focus_files,
            focus_symbols=escalation_decision.focus_symbols,
            warnings=[NO_LLM_WARNING],
        )

    prompt = build_deep_dive_prompt(
        review_inputs.diff_context,
        review_inputs.evidence_bundle,
        stage1_findings,
        escalation_decision,
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        DeepDiveFindings,
        require_success=not review_inputs.config.review.allow_tool_only_debug,
        failure_context="Deep-Dive LLM call",
    )
    if llm_result.result is None:
        return DeepDiveFindings(
            focus_files=escalation_decision.focus_files,
            focus_symbols=escalation_decision.focus_symbols,
            warnings=merge_warning_lists(
                llm_result.warnings,
                ["Deep-Dive LLM did not return structured findings."],
            ),
        )

    findings = llm_result.result
    confirmed_findings = [_normalize_deep_dive_issue(issue) for issue in findings.confirmed_findings]
    return findings.model_copy(
        deep=True,
        update={
            "focus_files": findings.focus_files or escalation_decision.focus_files,
            "focus_symbols": findings.focus_symbols or escalation_decision.focus_symbols,
            "confirmed_findings": confirmed_findings,
            "warnings": merge_warning_lists(llm_result.warnings, findings.warnings),
        },
    )


def _normalize_deep_dive_issue(issue: Issue) -> Issue:
    evidence_type = list(issue.evidence_type)
    if "deep_dive" not in evidence_type:
        evidence_type.append("deep_dive")
    return issue.model_copy(
        deep=True,
        update={
            "agent": "deep_dive",
            "evidence_type": evidence_type,
        },
    )
