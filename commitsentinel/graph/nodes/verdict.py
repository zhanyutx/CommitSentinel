"""Verdict agent scoring and aggregation."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from commitsentinel.config import SentinelConfig
from commitsentinel.constants import (
    REVIEW_MODE_LIVE_LLM,
    REVIEW_MODE_TOOL_ONLY_DEBUG,
    TOOL_ONLY_DEBUG_WARNING,
)
from commitsentinel.models.deep_dive import DeepDiveFindings
from commitsentinel.models.escalation import EscalationDecision, STAGE2_PENDING_REASON
from commitsentinel.models.findings import (
    AllFindings,
    HallucinatedCall,
    Issue,
    Override,
    SecretLeak,
    Severity,
    Vulnerability,
)
from commitsentinel.models.verdict import VerdictReport
from commitsentinel.verdict_utils import (
    PRIORITY_SECTION_ORDER,
    classify_issue_family,
    classify_issue_section,
    extract_issue_anchor,
    findings_warnings,
    has_security_justification,
    is_security_family,
    issue_severity_order,
)


@dataclass(frozen=True, slots=True)
class IndexedIssue:
    target_agent: str
    target_issue_index: int
    issue: Issue


@dataclass(slots=True)
class IssueCluster:
    family: str
    section: str
    anchor: str
    issues: list[Issue] = field(default_factory=list)


_CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}


def _severity_weight(config: SentinelConfig, severity: Severity) -> float:
    weights = config.review.scoring_weights.severities
    mapping = {
        Severity.CRITICAL: weights.critical,
        Severity.HIGH: weights.high,
        Severity.MEDIUM: weights.medium,
        Severity.LOW: weights.low,
        Severity.INFO: weights.info,
    }
    return mapping[severity]


def _agent_weight(config: SentinelConfig, agent: str) -> float:
    weights = config.review.scoring_weights.agents
    return getattr(weights, agent, 1.0)


def apply_overrides_to_findings(findings: AllFindings, overrides: list[Override]) -> AllFindings:
    findings = findings.model_copy(deep=True)
    dismissals = defaultdict(set)
    for override in overrides:
        if override.action == "dismiss" and override.target_agent and override.target_issue_index is not None:
            dismissals[override.target_agent].add(override.target_issue_index)

    if findings.logic_findings is not None:
        findings.logic_findings.issues = [
            issue
            for index, issue in enumerate(findings.logic_findings.issues)
            if index not in dismissals["logic_auditor"]
        ]
    if findings.hallucination_findings is not None:
        target_indexes = dismissals["hallucination_hunter"]
        suspicious_count = len(findings.hallucination_findings.suspicious_patterns)
        findings.hallucination_findings.suspicious_patterns = [
            issue
            for index, issue in enumerate(findings.hallucination_findings.suspicious_patterns)
            if index not in target_indexes
        ]
        findings.hallucination_findings.hallucinated_apis = [
            issue
            for index, issue in enumerate(findings.hallucination_findings.hallucinated_apis, start=suspicious_count)
            if index not in target_indexes
        ]
    if findings.security_findings is not None:
        target_indexes = dismissals["security_scanner"]
        vulnerability_count = len(findings.security_findings.vulnerabilities)
        findings.security_findings.vulnerabilities = [
            issue
            for index, issue in enumerate(findings.security_findings.vulnerabilities)
            if index not in target_indexes
        ]
        findings.security_findings.secrets_detected = [
            issue
            for index, issue in enumerate(findings.security_findings.secrets_detected, start=vulnerability_count)
            if index not in target_indexes
        ]
    if findings.consistency_findings is not None:
        target_indexes = dismissals["consistency_checker"]
        style_count = len(findings.consistency_findings.style_violations)
        findings.consistency_findings.style_violations = [
            issue
            for index, issue in enumerate(findings.consistency_findings.style_violations)
            if index not in target_indexes
        ]
        findings.consistency_findings.pattern_conflicts = [
            issue
            for index, issue in enumerate(findings.consistency_findings.pattern_conflicts, start=style_count)
            if index not in target_indexes
        ]
    if findings.test_coverage_findings is not None:
        target_indexes = dismissals["test_coverage_assessor"]
        edge_case_count = len(findings.test_coverage_findings.missing_edge_case_tests)
        findings.test_coverage_findings.missing_edge_case_tests = [
            issue
            for index, issue in enumerate(findings.test_coverage_findings.missing_edge_case_tests)
            if index not in target_indexes
        ]
        findings.test_coverage_findings.untested_functions = [
            issue
            for index, issue in enumerate(findings.test_coverage_findings.untested_functions, start=edge_case_count)
            if index not in target_indexes
        ]

    return findings


def iter_indexed_issues(findings: AllFindings) -> list[IndexedIssue]:
    indexed: list[IndexedIssue] = []

    if findings.logic_findings is not None:
        indexed.extend(
            IndexedIssue("logic_auditor", index, issue)
            for index, issue in enumerate(findings.logic_findings.issues)
        )

    if findings.hallucination_findings is not None:
        indexed.extend(
            IndexedIssue("hallucination_hunter", index, issue)
            for index, issue in enumerate(findings.hallucination_findings.suspicious_patterns)
        )
        suspicious_count = len(findings.hallucination_findings.suspicious_patterns)
        indexed.extend(
            IndexedIssue(
                "hallucination_hunter",
                suspicious_count + offset,
                _hallucinated_call_to_issue(item),
            )
            for offset, item in enumerate(findings.hallucination_findings.hallucinated_apis)
        )

    if findings.security_findings is not None:
        indexed.extend(
            IndexedIssue("security_scanner", index, _vulnerability_to_issue(item))
            for index, item in enumerate(findings.security_findings.vulnerabilities)
        )
        vulnerability_count = len(findings.security_findings.vulnerabilities)
        indexed.extend(
            IndexedIssue(
                "security_scanner",
                vulnerability_count + offset,
                _secret_to_issue(item),
            )
            for offset, item in enumerate(findings.security_findings.secrets_detected)
        )

    if findings.consistency_findings is not None:
        indexed.extend(
            IndexedIssue("consistency_checker", index, issue)
            for index, issue in enumerate(findings.consistency_findings.style_violations)
        )
        style_count = len(findings.consistency_findings.style_violations)
        indexed.extend(
            IndexedIssue("consistency_checker", style_count + offset, issue)
            for offset, issue in enumerate(findings.consistency_findings.pattern_conflicts)
        )

    if findings.test_coverage_findings is not None:
        indexed.extend(
            IndexedIssue("test_coverage_assessor", index, issue)
            for index, issue in enumerate(findings.test_coverage_findings.missing_edge_case_tests)
        )
        edge_count = len(findings.test_coverage_findings.missing_edge_case_tests)
        indexed.extend(
            IndexedIssue(
                "test_coverage_assessor",
                edge_count + offset,
                _untested_function_to_issue(name),
            )
            for offset, name in enumerate(findings.test_coverage_findings.untested_functions)
        )

    return indexed


def visible_indexed_issues(findings: AllFindings, overrides: list[Override]) -> list[IndexedIssue]:
    dismissals = defaultdict(set)
    for override in overrides:
        if override.action == "dismiss" and override.target_agent and override.target_issue_index is not None:
            dismissals[override.target_agent].add(override.target_issue_index)
    return [
        item
        for item in iter_indexed_issues(findings)
        if item.target_issue_index not in dismissals[item.target_agent]
        and _issue_within_specialist_boundary(item.issue)
    ]


def build_verdict(
    findings: AllFindings,
    *,
    config: SentinelConfig,
    overrides: list[Override] | None = None,
    engine: str,
    escalation_decision: EscalationDecision | None = None,
    deep_dive_findings: DeepDiveFindings | None = None,
) -> VerdictReport:
    applied_overrides = overrides or []
    working = apply_overrides_to_findings(findings, applied_overrides)
    filtered_findings = apply_specialist_boundary_filters(working)
    deep_dive_issues = _normalize_deep_dive_issues(deep_dive_findings)
    deduped_issues = _coalesce_priority_findings(
        [*filtered_findings.flatten_issues(), *deep_dive_issues]
    )

    raw_score = sum(
        _severity_weight(config, issue.severity) * _agent_weight(config, issue.agent)
        for issue in deduped_issues
    )
    impacted_files = {issue.file for issue in deduped_issues if issue.file}
    normalization_factor = max(1, len(impacted_files))
    normalized_score = min(10.0, round(raw_score / normalization_factor, 2))
    severity_label = _label_for_score(normalized_score)

    human_context = [
        override.context_note
        for override in applied_overrides
        if override.action == "add_context" and override.context_note
    ]

    notes = findings_warnings(filtered_findings)
    if deep_dive_findings is not None:
        notes.extend(deep_dive_findings.warnings)
        if deep_dive_findings.downgraded_findings:
            notes.append(
                "Deep-Dive downgraded findings without deleting Stage 1 results: "
                + "; ".join(deep_dive_findings.downgraded_findings[:5])
            )
        if deep_dive_findings.root_cause_hypothesis:
            notes.append(f"Deep-Dive root cause hypothesis: {deep_dive_findings.root_cause_hypothesis}")
    if engine == "langgraph" and not config.review.parallel_agents:
        notes.append(
            "Config `review.parallel_agents=false` is deprecated and ignored; CommitSentinel only supports the native LangGraph engine, and specialist execution remains graph-parallel."
        )
    review_mode = REVIEW_MODE_LIVE_LLM
    if config.review.allow_tool_only_debug:
        review_mode = REVIEW_MODE_TOOL_ONLY_DEBUG
        notes.append(TOOL_ONLY_DEBUG_WARNING)
    tooling_warnings, analysis_notes = _split_notes(notes)
    recommendations = _build_recommendations(deduped_issues, analysis_notes)
    stage2_reason = None
    stage2_ran = deep_dive_findings is not None
    if escalation_decision is not None and escalation_decision.should_escalate:
        stage2_reason = escalation_decision.reason if stage2_ran else STAGE2_PENDING_REASON

    return VerdictReport(
        review_mode=review_mode,
        overall_score=normalized_score,
        severity_label=severity_label,
        priority_findings=deduped_issues[:10],
        full_findings=filtered_findings,
        recommended_actions=recommendations,
        review_passed=normalized_score < config.review.verdict_threshold,
        tooling_warnings=tooling_warnings,
        analysis_notes=analysis_notes,
        human_context=human_context,
        engine=engine,
        stage2_ran=stage2_ran,
        stage2_reason=stage2_reason,
        escalation_triggers=escalation_decision.triggers if escalation_decision else [],
        escalation_focus_files=escalation_decision.focus_files if escalation_decision else [],
        escalation_focus_symbols=escalation_decision.focus_symbols if escalation_decision else [],
        deep_dive_summary=_deep_dive_summary(deep_dive_findings),
        deep_dive_confirmed_findings=deep_dive_issues,
        deep_dive_trace=deep_dive_findings.cross_file_trace if deep_dive_findings else [],
        deep_dive_uncertainties=deep_dive_findings.uncertainties if deep_dive_findings else [],
        deep_dive_downgraded_findings=deep_dive_findings.downgraded_findings if deep_dive_findings else [],
        deep_dive_reproduction_hints=deep_dive_findings.reproduction_hints if deep_dive_findings else [],
        deep_dive_suggested_tests=deep_dive_findings.suggested_tests if deep_dive_findings else [],
        deep_dive_suggested_fixes=deep_dive_findings.suggested_fixes if deep_dive_findings else [],
    )


def apply_specialist_boundary_filters(findings: AllFindings) -> AllFindings:
    filtered = findings.model_copy(deep=True)

    if filtered.logic_findings is not None:
        filtered.logic_findings.issues = [
            issue for issue in filtered.logic_findings.issues if _issue_within_specialist_boundary(issue)
        ]
    if filtered.hallucination_findings is not None:
        filtered.hallucination_findings.suspicious_patterns = [
            issue
            for issue in filtered.hallucination_findings.suspicious_patterns
            if _issue_within_specialist_boundary(issue)
        ]
    if filtered.consistency_findings is not None:
        filtered.consistency_findings.style_violations = [
            issue
            for issue in filtered.consistency_findings.style_violations
            if _issue_within_specialist_boundary(issue)
        ]
        filtered.consistency_findings.pattern_conflicts = [
            issue
            for issue in filtered.consistency_findings.pattern_conflicts
            if _issue_within_specialist_boundary(issue)
        ]
    if filtered.test_coverage_findings is not None:
        filtered.test_coverage_findings.missing_edge_case_tests = [
            issue
            for issue in filtered.test_coverage_findings.missing_edge_case_tests
            if _issue_within_specialist_boundary(issue)
        ]

    return filtered


def _normalize_deep_dive_issues(deep_dive_findings: DeepDiveFindings | None) -> list[Issue]:
    if deep_dive_findings is None:
        return []

    normalized: list[Issue] = []
    for issue in deep_dive_findings.confirmed_findings:
        evidence_type = list(issue.evidence_type)
        if "deep_dive" not in evidence_type:
            evidence_type.append("deep_dive")
        candidate = issue.model_copy(
            deep=True,
            update={
                "agent": "deep_dive",
                "evidence_type": evidence_type,
            },
        )
        if _issue_within_specialist_boundary(candidate):
            normalized.append(candidate)
    return normalized


def _deep_dive_summary(deep_dive_findings: DeepDiveFindings | None) -> str:
    if deep_dive_findings is None:
        return ""
    if deep_dive_findings.root_cause_hypothesis:
        return deep_dive_findings.root_cause_hypothesis
    confirmed_count = len(deep_dive_findings.confirmed_findings)
    downgraded_count = len(deep_dive_findings.downgraded_findings)
    return (
        f"Confirmed {confirmed_count} finding(s); "
        f"downgraded {downgraded_count} Stage 1 finding(s)."
    )


def _coalesce_priority_findings(issues: list[Issue]) -> list[Issue]:
    clusters: list[IssueCluster] = []
    for issue in issues:
        family = classify_issue_family(issue)
        section = classify_issue_section(issue)
        anchor = extract_issue_anchor(issue)
        matched = next(
            (
                cluster
                for cluster in clusters
                if _same_root_cause(
                    issue,
                    cluster,
                    family=family,
                    section=section,
                    anchor=anchor,
                )
            ),
            None,
        )
        if matched is None:
            clusters.append(IssueCluster(family=family, section=section, anchor=anchor, issues=[issue]))
        else:
            matched.issues.append(issue)
            if not matched.anchor and anchor:
                matched.anchor = anchor

    merged = [_merge_cluster(cluster) for cluster in clusters]
    merged.sort(key=_priority_sort_key)
    return merged


def _merge_cluster(cluster: IssueCluster) -> Issue:
    representative = min(cluster.issues, key=_primary_issue_rank)
    highest_severity = min(cluster.issues, key=lambda item: issue_severity_order(item.severity)).severity
    related_agents = sorted({item.agent for item in cluster.issues if item.agent != representative.agent})
    confidence = min(cluster.issues, key=lambda item: _CONFIDENCE_RANK[item.confidence]).confidence
    source = _merge_sources(cluster.issues)
    evidence_type = _merge_string_field(cluster.issues, "evidence_type")
    suggested_tests = _merge_string_field(cluster.issues, "suggested_tests")
    suggested_fix = _merge_suggested_fix(representative, cluster.issues)
    uncertainty = _merge_uncertainty(cluster.issues)

    evidence: list[str] = []
    for item in cluster.issues:
        anchor = extract_issue_anchor(item)
        if anchor:
            _append_unique(evidence, anchor)
        for detail in item.evidence:
            _append_unique(evidence, detail)
        if item is not representative and item.description != representative.description:
            _append_unique(evidence, f"{item.agent}: {item.description}")

    return representative.model_copy(
        deep=True,
        update={
            "severity": highest_severity,
            "related_agents": related_agents,
            "evidence": evidence,
            "confidence": confidence,
            "source": source,
            "evidence_type": evidence_type,
            "suggested_fix": suggested_fix,
            "suggested_tests": suggested_tests,
            "uncertainty": uncertainty,
        },
    )


def _merge_sources(issues: list[Issue]) -> str:
    sources = {issue.source for issue in issues}
    if "hybrid" in sources or len(sources) > 1:
        return "hybrid"
    return next(iter(sources), "llm")


def _merge_string_field(issues: list[Issue], field_name: str) -> list[str]:
    values: list[str] = []
    for issue in issues:
        for value in getattr(issue, field_name):
            _append_unique(values, value)
    return values


def _merge_suggested_fix(representative: Issue, issues: list[Issue]) -> str | None:
    if representative.suggested_fix and representative.suggested_fix.strip():
        return representative.suggested_fix.strip()
    for issue in issues:
        if issue.suggested_fix and issue.suggested_fix.strip():
            return issue.suggested_fix.strip()
    return None


def _merge_uncertainty(issues: list[Issue]) -> str | None:
    notes: list[str] = []
    for issue in issues:
        if issue.uncertainty:
            _append_unique(notes, issue.uncertainty)
        if len(notes) >= 3:
            break
    if not notes:
        return None
    merged = " | ".join(notes)
    if len(merged) > 320:
        return f"{merged[:317].rstrip()}..."
    return merged


def _same_root_cause(
    issue: Issue,
    cluster: IssueCluster,
    *,
    family: str,
    section: str,
    anchor: str,
) -> bool:
    reference = cluster.issues[0]
    if issue.file != reference.file:
        return False

    anchor_match = bool(anchor and cluster.anchor and anchor.casefold() == cluster.anchor.casefold())
    lines_nearby = _lines_are_nearby(issue.line, reference.line)

    if section == "missing_tests":
        if anchor_match:
            return True
        return (
            issue.line == reference.line
            and issue.category == reference.category
            and issue.description == reference.description
        )

    return family == cluster.family and (anchor_match or lines_nearby)


def _priority_sort_key(issue: Issue) -> tuple[int, int, str, int]:
    return (
        PRIORITY_SECTION_ORDER.index(classify_issue_section(issue)),
        issue_severity_order(issue.severity),
        issue.file,
        issue.line or 0,
    )


def _primary_issue_rank(issue: Issue) -> tuple[int, int, int, int]:
    family = classify_issue_family(issue)
    agent_priority = {
        "unsafe_dynamic_execution": {
            "security_scanner": 0,
            "logic_auditor": 1,
            "hallucination_hunter": 2,
            "consistency_checker": 3,
        },
        "sql_injection": {
            "security_scanner": 0,
            "logic_auditor": 1,
            "hallucination_hunter": 2,
            "consistency_checker": 3,
        },
        "secret_exposure": {"security_scanner": 0},
        "security_vulnerability": {"security_scanner": 0, "logic_auditor": 1},
        "runtime_api_mismatch": {"hallucination_hunter": 0, "logic_auditor": 1},
        "input_validation": {"logic_auditor": 0, "security_scanner": 1},
        "missing_test": {"test_coverage_assessor": 0},
        "consistency": {"consistency_checker": 0},
    }.get(family, {})
    return (
        issue_severity_order(issue.severity),
        agent_priority.get(issue.agent, 9),
        issue.line or 0,
        len(issue.description),
    )


def _split_notes(notes: list[str]) -> tuple[list[str], list[str]]:
    tooling_warnings: list[str] = []
    analysis_notes: list[str] = []
    for note in notes:
        target = tooling_warnings if _is_tooling_warning(note) else analysis_notes
        _append_unique(target, note)
    return tooling_warnings, analysis_notes


def _build_recommendations(priority_findings: list[Issue], analysis_notes: list[str]) -> list[str]:
    actions: list[str] = []

    for issue in priority_findings:
        family = classify_issue_family(issue)
        anchor = extract_issue_anchor(issue)
        text = " ".join([issue.description, *issue.evidence]).lower()

        if family == "unsafe_dynamic_execution":
            if anchor.startswith("eval("):
                _append_unique(actions, f"Remove `{anchor}` and replace it with explicit numeric parsing on validated input.")
            elif "pickle.loads" in anchor or "pickle.loads" in text:
                _append_unique(
                    actions,
                    "Remove `pickle.loads(...)` from untrusted input paths or replace it with a safe serialization format.",
                )
            else:
                _append_unique(
                    actions,
                    "Remove the unsafe dynamic execution path and replace it with explicit parsing or safe dispatch.",
                )
        elif family == "sql_injection":
            _append_unique(
                actions,
                "Replace interpolated SQL construction with parameterized queries on the affected code path.",
            )
        elif family == "secret_exposure":
            _append_unique(
                actions,
                "Remove the hard-coded secret from the diff and rotate the exposed credential.",
            )
        elif family == "security_vulnerability":
            _append_unique(actions, "Address the flagged security vulnerability on the affected code path.")
        elif family == "runtime_api_mismatch":
            _append_unique(
                actions,
                "Align the changed imports, attributes, and call signatures with the installed runtime and project modules.",
            )
        elif family == "input_validation":
            if "negative quantity" in text or "abs(quantity)" in text.replace(" ", ""):
                _append_unique(
                    actions,
                    "Restore fail-fast handling for negative quantities instead of silently normalizing them.",
                )
            elif "percent" in text:
                _append_unique(
                    actions,
                    "Restore `0 <= percent <= 100` validation before applying the discount.",
                )
            else:
                _append_unique(actions, "Restore the removed validation or guard conditions on the changed code path.")
        elif family == "missing_test":
            _append_unique(
                actions,
                "Add regression tests that cover the affected validation and error-path behavior before merging.",
            )

    joined_notes = " ".join(note.lower() for note in analysis_notes)
    if "0 <= percent <= 100" in joined_notes or "invalid percentages" in joined_notes:
        _append_unique(actions, "Restore `0 <= percent <= 100` validation before applying the discount.")
    if "negative quantity" in joined_notes:
        _append_unique(
            actions,
            "Restore fail-fast handling for negative quantities instead of silently normalizing them.",
        )
    if "valueerror" in joined_notes:
        _append_unique(actions, "Add regression tests that lock in the current `ValueError`-based validation behavior.")

    if not actions:
        actions.append("Address the highest-severity findings and rerun the review.")
    return actions[:6]


def _issue_within_specialist_boundary(issue: Issue) -> bool:
    family = classify_issue_family(issue)
    if not is_security_family(family):
        return True
    return has_security_justification(issue)


def _is_tooling_warning(note: str) -> bool:
    lowered = note.lower()
    return any(
        token in lowered
        for token in (
            "not installed",
            "not found",
            "returned non-json",
            "returned findings with exit code",
            "returned invalid json",
            "execution failed",
            "skipping",
            "timed out",
            "llm unavailable",
            "live llm",
            "active commitsentinel interpreter",
            "ignored by the native langgraph engine",
            "commitsentinel only supports the native langgraph engine",
            "truncated for review",
            "diff exceeded",
        )
    )


def _label_for_score(score: float) -> str:
    if score >= 8.0:
        return "CRITICAL"
    if score >= 6.0:
        return "HIGH"
    if score >= 4.0:
        return "MEDIUM"
    if score >= 2.0:
        return "LOW"
    return "CLEAN"


def _hallucinated_call_to_issue(item: HallucinatedCall) -> Issue:
    evidence = [item.suggested_signature] if item.suggested_signature else []
    anchor = item.symbol if "(" in item.symbol else ""
    if anchor:
        evidence.append(anchor)
    return Issue(
        file=item.file,
        line=item.line,
        category="hallucinated_api",
        description=f"{item.symbol}: {item.reason}",
        severity=Severity.HIGH,
        agent="hallucination_hunter",
        evidence=evidence,
    )


def _vulnerability_to_issue(item: Vulnerability) -> Issue:
    return Issue(
        file=item.file,
        line=item.line,
        category="security_vulnerability",
        description=f"{item.title}: {item.description}",
        severity=item.severity,
        agent="security_scanner",
        evidence=item.evidence,
    )


def _secret_to_issue(item: SecretLeak) -> Issue:
    return Issue(
        file=item.file,
        line=item.line,
        category="secret_detected",
        description=f"Potential {item.secret_type} exposure: {item.preview}",
        severity=Severity.CRITICAL,
        agent="security_scanner",
        evidence=[item.preview],
    )


def _untested_function_to_issue(name: str) -> Issue:
    return Issue(
        file="tests",
        line=None,
        category="missing_test",
        description=f"No tests found for `{name}`.",
        severity=Severity.MEDIUM,
        agent="test_coverage_assessor",
        evidence=[name],
    )


def _lines_are_nearby(left: int | None, right: int | None) -> bool:
    if left is None or right is None:
        return left == right
    return abs(left - right) <= 2


def _append_unique(values: list[str], value: str) -> None:
    normalized = value.strip()
    if normalized and normalized not in values:
        values.append(normalized)
