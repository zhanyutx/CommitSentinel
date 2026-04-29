"""Escalation gate for deciding whether Stage 2 is needed."""

from __future__ import annotations

from pathlib import PurePosixPath

from commitsentinel.config import SentinelConfig
from commitsentinel.graph.state import (
    CommitSentinelState,
    collect_findings_from_state,
    deserialize_config,
    deserialize_evidence_bundle,
    serialize_model,
)
from commitsentinel.models.escalation import EscalationDecision
from commitsentinel.models.evidence import BehaviorChange, CallsiteImpact, EvidenceBundle
from commitsentinel.models.findings import AllFindings, Issue, Severity
from commitsentinel.verdict_utils import extract_issue_anchor


CONTRACT_BEHAVIOR_TOKENS = ("public_api", "signature", "exception", "return", "validation")
STYLE_ONLY_CATEGORIES = {"style_violation", "naming_style", "class_style", "logging_pattern"}
TRIGGER_CALLSITE_IMPACTS = "callsite_impacts_present"
TRIGGER_UNCERTAIN_HIGH_SEVERITY = "uncertain_high_severity_finding"
TRIGGER_MULTI_REVIEWER_ANCHOR = "multi_reviewer_same_anchor"
TRIGGER_CONTRACT_BEHAVIOR_CHANGE = "contract_behavior_change"
TRIGGER_MULTI_FILE_PYTHON_CHANGE = "multi_file_production_python_change"


def determine_escalation(
    evidence_bundle: EvidenceBundle | None,
    findings: AllFindings,
    config: SentinelConfig,
) -> EscalationDecision:
    """Apply deterministic Stage 2 escalation rules."""
    _ = config
    bundle = evidence_bundle or EvidenceBundle()
    issues = findings.flatten_issues()
    triggers: list[str] = []
    reasons: list[str] = []
    focus_files: list[str] = []
    focus_symbols: list[str] = []

    if bundle.callsite_impacts:
        _append_trigger(
            triggers,
            reasons,
            TRIGGER_CALLSITE_IMPACTS,
            f"{len(bundle.callsite_impacts)} callsite impact(s) require caller-aware review.",
        )
        _collect_callsite_focus(bundle.callsite_impacts, focus_files, focus_symbols)

    uncertain_high_severity = [
        issue
        for issue in issues
        if issue.severity in {Severity.HIGH, Severity.CRITICAL} and issue.confidence != "high"
    ]
    if uncertain_high_severity:
        _append_trigger(
            triggers,
            reasons,
            TRIGGER_UNCERTAIN_HIGH_SEVERITY,
            "HIGH/CRITICAL finding(s) have less than high confidence.",
        )
        _collect_issue_focus(uncertain_high_severity, focus_files, focus_symbols)

    multi_reviewer_anchor = _find_multi_reviewer_anchor(issues)
    if multi_reviewer_anchor is not None:
        anchor_label, anchor_issues = multi_reviewer_anchor
        _append_trigger(
            triggers,
            reasons,
            TRIGGER_MULTI_REVIEWER_ANCHOR,
            f"Multiple reviewers point to the same anchor: {anchor_label}.",
        )
        _collect_issue_focus(anchor_issues, focus_files, focus_symbols)

    contract_changes = [
        item for item in bundle.behavior_changes if _is_contract_behavior_change(item)
    ]
    if contract_changes:
        _append_trigger(
            triggers,
            reasons,
            TRIGGER_CONTRACT_BEHAVIOR_CHANGE,
            (
                "Behavior change touches a public contract, signature, exception, "
                "return, or validation path."
            ),
        )
        _collect_behavior_focus(contract_changes, focus_files, focus_symbols)

    production_python_files = sorted(
        path for path in _unique(bundle.changed_files) if _is_production_python(path)
    )
    if len(production_python_files) >= 3:
        _append_trigger(
            triggers,
            reasons,
            TRIGGER_MULTI_FILE_PYTHON_CHANGE,
            f"{len(production_python_files)} production Python files changed.",
        )
        focus_files.extend(production_python_files)

    if not triggers:
        reason = (
            "only_low_info_consistency_style_findings"
            if _only_low_info_consistency_style_findings(issues)
            else "no_escalation_triggers"
        )
        return EscalationDecision(should_escalate=False, reason=reason)

    return EscalationDecision(
        should_escalate=True,
        reason="; ".join(reasons),
        focus_files=sorted(_unique(focus_files)),
        focus_symbols=sorted(_unique(focus_symbols)),
        triggers=triggers,
    )


def escalation_gate_node(state: CommitSentinelState) -> CommitSentinelState:
    evidence_bundle = deserialize_evidence_bundle(state.get("evidence_bundle"))
    findings = collect_findings_from_state(state)
    config = deserialize_config(state["config"])
    decision = determine_escalation(evidence_bundle, findings, config)
    return {"escalation_decision": serialize_model(decision)}


def _append_trigger(
    triggers: list[str],
    reasons: list[str],
    trigger: str,
    reason: str,
) -> None:
    if trigger not in triggers:
        triggers.append(trigger)
        reasons.append(reason)


def _collect_issue_focus(
    issues: list[Issue],
    focus_files: list[str],
    focus_symbols: list[str],
) -> None:
    for issue in issues:
        if issue.file:
            focus_files.append(issue.file)
        anchor = extract_issue_anchor(issue)
        if anchor:
            focus_symbols.append(anchor)


def _collect_callsite_focus(
    impacts: list[CallsiteImpact],
    focus_files: list[str],
    focus_symbols: list[str],
) -> None:
    for impact in impacts:
        if impact.caller_file:
            focus_files.append(impact.caller_file)
        if impact.changed_symbol:
            focus_symbols.append(impact.changed_symbol)


def _collect_behavior_focus(
    changes: list[BehaviorChange],
    focus_files: list[str],
    focus_symbols: list[str],
) -> None:
    for change in changes:
        if change.file:
            focus_files.append(change.file)
        if change.symbol:
            focus_symbols.append(change.symbol)


def _find_multi_reviewer_anchor(issues: list[Issue]) -> tuple[str, list[Issue]] | None:
    grouped: dict[str, tuple[str, list[Issue], set[str]]] = {}
    for issue in issues:
        reviewers = {issue.agent, *issue.related_agents}
        for key, label in _issue_anchor_keys(issue):
            if key not in grouped:
                grouped[key] = (label, [], set())
            grouped[key][1].append(issue)
            grouped[key][2].update(reviewer for reviewer in reviewers if reviewer)

    candidates = [
        (label, anchor_issues)
        for label, anchor_issues, reviewers in grouped.values()
        if len(reviewers) > 1
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: item[0])[0]


def _issue_anchor_keys(issue: Issue) -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    if issue.file and issue.line is not None:
        label = f"{issue.file}:{issue.line}"
        keys.append((f"line:{label}", label))
    anchor = extract_issue_anchor(issue)
    if issue.file and anchor:
        label = f"{issue.file}:{anchor}"
        keys.append((f"anchor:{issue.file}:{anchor.casefold()}", label))
    return keys


def _is_contract_behavior_change(change: BehaviorChange) -> bool:
    normalized = change.change_type.casefold()
    return any(token in normalized for token in CONTRACT_BEHAVIOR_TOKENS)


def _is_production_python(path: str) -> bool:
    normalized = path.replace("\\", "/")
    parsed = PurePosixPath(normalized)
    if parsed.suffix != ".py":
        return False
    parts = parsed.parts
    name = parsed.name
    return not (
        "tests" in parts
        or name.startswith("test_")
        or name.endswith("_test.py")
    )


def _only_low_info_consistency_style_findings(issues: list[Issue]) -> bool:
    if not issues:
        return False
    return all(
        issue.agent == "consistency_checker"
        and issue.category in STYLE_ONLY_CATEGORIES
        and issue.severity in {Severity.LOW, Severity.INFO}
        for issue in issues
    )


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
