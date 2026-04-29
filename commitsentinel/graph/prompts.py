"""Prompt builders for specialist reviewers."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel

from commitsentinel.diff.models import DiffContext
from commitsentinel.models.evidence import EvidenceBundle
from commitsentinel.models.escalation import EscalationDecision
from commitsentinel.models.findings import AllFindings

_MAX_CHANGED_FILES = 20
_MAX_EVIDENCE_ITEMS = 8
_MAX_WARNINGS = 8
_MAX_TEXT_CHARS = 600
_MAX_DIFF_CHARS = 12_000

_ISSUE_SCHEMA_HINT = (
    'Issue object fields: {"file": string, "line": integer|null, "category": string, '
    '"description": string, "severity": "CRITICAL|HIGH|MEDIUM|LOW|INFO", '
    '"agent": string, "evidence": string[], "confidence": "high|medium|low", '
    '"source": "deterministic|tool|llm|hybrid", "evidence_type": string[], '
    '"suggested_fix": string|null, "suggested_tests": string[], '
    '"uncertainty": string|null}. Emit all fields for each Issue. '
    "evidence, evidence_type, and suggested_tests must be JSON arrays of strings."
)


def build_logic_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_findings: BaseModel,
) -> str:
    return _build_prompt(
        role="CommitSentinel Logic Auditor",
        scope=(
            "Find semantic, behavioral, control-flow, validation, error-handling, and "
            "state-management regressions introduced by the reviewed diff."
        ),
        schema_name="LogicFindings",
        must_check=[
            "Changed branches, guards, default values, exception paths, and return contracts.",
            "Input validation that was removed, weakened, bypassed, or silently normalized.",
            "Tool evidence from AST and lint checks when it points to changed runtime behavior.",
            "Callsite or behavior evidence that shows a user-visible regression risk.",
        ],
        must_not_report=[
            "Standalone security vulnerabilities unless the same evidence proves a logic "
            "regression.",
            "Pure naming, formatting, import-order, or convention issues.",
            "Missing tests unless the missing test is only supporting evidence for a logic bug.",
            "Anything already present in preliminary findings unless adding distinct evidence.",
        ],
        severity_rules=(
            "CRITICAL only for likely data loss, unsafe irreversible behavior, or broad outage. "
            "HIGH for likely incorrect behavior on a common path. MEDIUM for plausible edge-case "
            "regressions with concrete evidence. LOW/INFO for narrow or informational risks."
        ),
        output_schema_hint=(
            'Return only JSON matching LogicFindings: {"issues": [], "confidence": 0.0, '
            '"summary": "", "warnings": []}. Each issues element must be a complete Issue. '
            f"{_ISSUE_SCHEMA_HINT} Put concrete support in each Issue.evidence."
        ),
        diff_context=diff_context,
        evidence_bundle=evidence_bundle,
        preliminary_label="Preliminary findings",
        preliminary=preliminary_findings,
    )


def build_hallucination_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_findings: BaseModel,
) -> str:
    return _build_prompt(
        role="CommitSentinel Hallucination Hunter",
        scope=(
            "Find invented, unavailable, or incorrectly used APIs, imports, attributes, symbols, "
            "and call signatures in the reviewed diff."
        ),
        schema_name="HallucinationFindings",
        must_check=[
            "Imports that cannot resolve in the local project or configured environment.",
            "Attribute access and function calls that do not match known module members.",
            "Call signatures that conflict with local source, stubs, or documented signatures.",
            "Renamed or removed symbols when callsite evidence shows compatibility breakage.",
        ],
        must_not_report=[
            "Generic security, style, or test coverage issues.",
            "Speculative API concerns without local tool, diff, or repo evidence.",
            "Pre-existing unresolved imports outside the changed code path.",
            "Anything already present in preliminary findings unless adding distinct evidence.",
        ],
        severity_rules=(
            "HIGH for calls/imports likely to fail at runtime on an exercised path. MEDIUM for "
            "compatibility risks on narrower paths. LOW/INFO for uncertain compatibility notes "
            "that still have concrete evidence."
        ),
        output_schema_hint=(
            'Return only JSON matching HallucinationFindings: {"hallucinated_apis": [], '
            '"suspicious_patterns": [], "confidence": 0.0, "summary": "", "warnings": []}. '
            "Each suspicious_patterns element must be a complete Issue. "
            f"{_ISSUE_SCHEMA_HINT} "
            "For hallucinated_apis, cite the evidence source in reason or suggested_signature "
            "because that schema item has no evidence list."
        ),
        diff_context=diff_context,
        evidence_bundle=evidence_bundle,
        preliminary_label="Preliminary findings",
        preliminary=preliminary_findings,
    )


def build_security_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_findings: BaseModel,
) -> str:
    return _build_prompt(
        role="CommitSentinel Security Scanner",
        scope=(
            "Find concrete security vulnerabilities and likely secret exposures introduced by "
            "the reviewed diff."
        ),
        schema_name="SecurityFindings",
        must_check=[
            "Injection, unsafe dynamic execution, deserialization, authz/authn, path, and "
            "SSRF risks.",
            "Secrets or credentials exposed in added diff lines.",
            "Security tool evidence from semgrep, secret scanning, and lightweight static "
            "patterns.",
            "Whether changed validation or escaping creates an exploitable path.",
        ],
        must_not_report=[
            "General code quality, style, or test coverage concerns.",
            "Vulnerabilities not reachable from the changed code or not backed by evidence.",
            "Dependency CVEs unless the diff directly introduces the vulnerable dependency or use.",
            "Anything already present in preliminary findings unless adding distinct evidence.",
        ],
        severity_rules=(
            "CRITICAL for likely credential exposure, code execution, or direct exploitable "
            "injection. HIGH for reachable security bypass or sensitive data exposure. MEDIUM "
            "for plausible exploit paths needing conditions. LOW/INFO for hardening notes."
        ),
        output_schema_hint=(
            'Return only JSON matching SecurityFindings: {"vulnerabilities": [], '
            '"secrets_detected": [], "confidence": 0.0, "summary": "", "warnings": []}. '
            "Put specific, concrete support in Vulnerability.evidence; for SecretLeak, the "
            "preview/file/line must be the evidence."
        ),
        diff_context=diff_context,
        evidence_bundle=evidence_bundle,
        preliminary_label="Preliminary findings",
        preliminary=preliminary_findings,
    )


def build_consistency_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_findings: BaseModel,
    *,
    codebase_context: BaseModel,
    naming_patterns: BaseModel,
) -> str:
    return _build_prompt(
        role="CommitSentinel Consistency Checker",
        scope=(
            "Find changed code that conflicts with established local project conventions, naming, "
            "logging, structure, or API patterns."
        ),
        schema_name="ConsistencyFindings",
        must_check=[
            "Naming, organization, logging, and public API conventions demonstrated by repo "
            "samples.",
            "Pattern conflicts between the changed code and nearby or sampled project code.",
            "Whether convention evidence is local and repeated enough to justify a finding.",
            "Tool-generated naming patterns and sampled repo context as supporting evidence.",
        ],
        must_not_report=[
            "Security, logic, hallucinated API, or missing-test findings without a convention "
            "conflict.",
            "One-off preferences, subjective style opinions, or formatting-only concerns.",
            "Large refactor suggestions unrelated to the changed lines.",
            "Anything already present in preliminary findings unless adding distinct evidence.",
        ],
        severity_rules=(
            "Use LOW for most convention conflicts. MEDIUM only when the mismatch is likely to "
            "confuse callers or break established extension patterns. Do not use HIGH/CRITICAL "
            "for style-only findings."
        ),
        output_schema_hint=(
            'Return only JSON matching ConsistencyFindings: {"style_violations": [], '
            '"pattern_conflicts": [], "confidence": 0.0, "summary": "", "warnings": []}. '
            "Each style_violations and pattern_conflicts element must be a complete Issue. "
            f"{_ISSUE_SCHEMA_HINT} "
            "Put local repo support in each Issue.evidence."
        ),
        diff_context=diff_context,
        evidence_bundle=evidence_bundle,
        preliminary_label="Preliminary findings",
        preliminary=preliminary_findings,
        extra_inputs={
            "Repo context sample": codebase_context,
            "Naming patterns": naming_patterns,
        },
    )


def build_test_coverage_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_findings: BaseModel,
    *,
    function_extraction: Any,
    coverage_map: BaseModel,
) -> str:
    return _build_prompt(
        role="CommitSentinel Test Coverage Assessor",
        scope=(
            "Find meaningful test coverage gaps for new or changed behavior introduced by the "
            "reviewed diff."
        ),
        schema_name="TestCoverageFindings",
        must_check=[
            "New public functions, changed public behavior, changed error paths, and risky "
            "branches.",
            "EvidenceBundle test_signals, coverage map entries, and existing test references.",
            "Whether missing scenarios are tied to changed behavior rather than broad coverage "
            "wishes.",
            "Edge cases around validation, exceptions, boundaries, and externally visible "
            "outcomes.",
        ],
        must_not_report=[
            "Blanket requests for tests without a changed behavior or concrete missing scenario.",
            "Security, style, or hallucinated API findings unless they define the missing test "
            "scenario.",
            "Private helper-only or thin compatibility wrapper gaps unless user-facing behavior "
            "changes.",
            "Anything already present in preliminary findings unless adding distinct evidence.",
        ],
        severity_rules=(
            "MEDIUM for important changed behavior lacking targeted tests. LOW for narrow edge "
            "cases or test-strength concerns. HIGH only when an untested path guards critical "
            "money, auth, data loss, or safety behavior."
        ),
        output_schema_hint=(
            'Return only JSON matching TestCoverageFindings: {"untested_functions": [], '
            '"missing_edge_case_tests": [], "coverage_delta_estimate": "", "confidence": 0.0, '
            '"summary": "", "warnings": []}. Each missing_edge_case_tests element must be a '
            f"complete Issue object. {_ISSUE_SCHEMA_HINT} "
            'agent must be "test_coverage_assessor"; category should usually be '
            '"missing_error_path_test" or "missing_test". Do not emit shorthand objects. '
            "Prefer missing_edge_case_tests with Issue.evidence; "
            "for string-only untested_functions, cite the backing test signal or coverage map in "
            "summary or warnings."
        ),
        diff_context=diff_context,
        evidence_bundle=evidence_bundle,
        preliminary_label="Preliminary findings",
        preliminary=preliminary_findings,
        extra_inputs={
            "Function extraction": function_extraction,
            "Coverage map": coverage_map,
        },
    )


def build_deep_dive_prompt(
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    stage1_findings: AllFindings,
    escalation_decision: EscalationDecision,
) -> str:
    focus_files = escalation_decision.focus_files or [
        item.path for item in diff_context.changed_files[:_MAX_CHANGED_FILES]
    ]
    focus_symbols = escalation_decision.focus_symbols
    payloads = [
        f"Review diff context:\n{_format_diff_context(diff_context)}",
        "EvidenceBundle JSON fragment (compressed; empty object means no collected evidence):\n"
        f"{_json_fragment(_compact_evidence_bundle(evidence_bundle))}",
        f"Stage 1 findings JSON fragment:\n{_json_fragment(stage1_findings)}",
        f"EscalationDecision JSON fragment:\n{_json_fragment(escalation_decision)}",
    ]

    return "\n\n".join(
        [
            "Role\nCommitSentinel Stage 2 Deep-Dive Agent.",
            (
                "Bounded scope\n"
                "- Do not scan whole repo.\n"
                "- Use only the provided review diff, EvidenceBundle, Stage 1 findings, and "
                "EscalationDecision focus files/focus symbols.\n"
                f"- Focus files: {_compact_value(focus_files) or 'None.'}\n"
                f"- Focus symbols: {_compact_value(focus_symbols) or 'None.'}\n"
                "- If a file or symbol is not in the focus set, discuss it only when the "
                "provided EvidenceBundle or review diff directly traces it to a focus item."
            ),
            (
                "Inputs\n"
                "- Bounded review diff only; do not infer from repository files not shown here.\n"
                "- Compressed EvidenceBundle with tool, behavior, callsite, and test signals.\n"
                "- Stage 1 findings from the specialist agents.\n"
                "- EscalationDecision with reason, triggers, focus files, and focus symbols."
            ),
            (
                "Must confirm/downgrade/add only narrowly scoped findings\n"
                "- Confirm Stage 1 findings only when the supplied evidence supports the same "
                "root cause.\n"
                "- Downgrade Stage 1 findings by listing their stable identifier or short "
                "description in downgraded_findings; do not delete Stage 1 findings.\n"
                "- Add a new finding only when it is tightly tied to the focus files/symbols "
                "and backed by concrete supplied evidence.\n"
                "- Prefer one root-cause finding over duplicate symptoms."
            ),
            (
                "Evidence rules\n"
                "- Every confirmed_findings Issue must cite concrete evidence from the review "
                "diff, EvidenceBundle, Stage 1 finding evidence, or escalation trace.\n"
                "- Do not use Stage 1 conclusions alone as proof; cite the underlying diff, "
                "tool, callsite, behavior, or test evidence.\n"
                "- Put unresolved assumptions in uncertainties instead of turning them into "
                "confirmed findings.\n"
                '- Use agent "deep_dive" for confirmed_findings unless preserving a more '
                "specific already-confirmed agent is essential.\n"
                '- Use source "hybrid" when combining tool/diff evidence with LLM reasoning, '
                'or source "llm" only when the evidence is solely in the provided text.\n'
                "- Set confidence explicitly to high, medium, or low."
            ),
            (
                "Output schema hint\n"
                'Return only JSON matching DeepDiveFindings: {"focus_files": [], '
                '"focus_symbols": [], "root_cause_hypothesis": "", '
                '"confirmed_findings": [], "downgraded_findings": [], '
                '"cross_file_trace": [], "reproduction_hints": [], "suggested_tests": [], '
                '"suggested_fixes": [], "uncertainties": [], "warnings": []}. '
                "Each confirmed_findings element must be a complete Issue. "
                f"{_ISSUE_SCHEMA_HINT}"
            ),
            "Input payloads\n" + "\n\n".join(payloads),
        ]
    )


def _build_prompt(
    *,
    role: str,
    scope: str,
    schema_name: str,
    must_check: Sequence[str],
    must_not_report: Sequence[str],
    severity_rules: str,
    output_schema_hint: str,
    diff_context: DiffContext,
    evidence_bundle: EvidenceBundle | None,
    preliminary_label: str,
    preliminary: Any,
    extra_inputs: Mapping[str, Any] | None = None,
) -> str:
    extra_sections = []
    for label, value in (extra_inputs or {}).items():
        extra_sections.append(f"{label} JSON fragment:\n{_json_fragment(value)}")

    payloads = [
        f"Diff context:\n{_format_diff_context(diff_context)}",
        "EvidenceBundle JSON fragment (compressed; empty object means no collected evidence):\n"
        f"{_json_fragment(_compact_evidence_bundle(evidence_bundle))}",
        f"{preliminary_label} JSON fragment:\n{_json_fragment(preliminary)}",
        *extra_sections,
    ]

    return "\n\n".join(
        [
            f"Role\n{role}.",
            f"Scope\n{scope}",
            (
                "Inputs\n"
                f"- Target output schema: {schema_name}.\n"
                "- Bounded diff context: changed files, counts, warnings, and review diff only.\n"
                "- Compressed EvidenceBundle JSON fragment with collected tool/repo/test "
                "evidence.\n"
                "- Preliminary findings from deterministic checks; Do not duplicate preliminary "
                "findings.\n"
                "- Optional specialist context fragments listed below."
            ),
            _bullet_section("Must check", must_check),
            _bullet_section("Must not report", must_not_report),
            (
                "Evidence rules\n"
                "- Every issue must cite at least one concrete diff/tool/repo evidence item.\n"
                "- Cite exact file/line, diff snippet, tool evidence source/category/symbol, "
                "or repo context that supports the issue.\n"
                "- Do not treat preliminary findings alone as evidence; cite the underlying "
                "diff/tool/repo evidence.\n"
                "- Put weak evidence in uncertainty/warnings instead of emitting a primary issue."
            ),
            f"Severity rules\n{severity_rules}",
            (
                "Dedup rules\n"
                "- Do not duplicate preliminary findings or rephrase the same root cause.\n"
                "- Merge repeated symptoms that share the same file, line, symbol, and fix.\n"
                "- Prefer one higher-quality finding over several overlapping findings."
            ),
            (
                "Uncertainty rules\n"
                "- If evidence is incomplete, lower confidence and add an Uncertainty note to "
                "warnings.\n"
                "- If a claim requires assumptions not present in the diff, tools, or repo "
                "context, "
                "do not report it as an issue.\n"
                "- Keep warnings short and tied to missing or weak evidence."
            ),
            f"Output schema hint\n{output_schema_hint}",
            "Input payloads\n" + "\n\n".join(payloads),
        ]
    )


def _bullet_section(title: str, items: Sequence[str]) -> str:
    return title + "\n" + "\n".join(f"- {item}" for item in items)


def _format_diff_context(diff_context: DiffContext) -> str:
    changed = [
        _format_changed_file(item)
        for item in diff_context.changed_files[:_MAX_CHANGED_FILES]
    ]
    omitted = len(diff_context.changed_files) - len(changed)
    if omitted > 0:
        changed.append(f"... {omitted} more")
    return "\n".join(
        [
            f"Source: {diff_context.source}",
            f"Changed files: {', '.join(changed) or 'no files'}",
            f"Additions: {diff_context.total_additions}",
            f"Deletions: {diff_context.total_deletions}",
            (
                "Prompt diff lines: "
                f"{diff_context.review_diff_lines}/"
                f"{diff_context.total_diff_lines or diff_context.review_diff_lines}"
            ),
            f"Warnings: {_compact_value(diff_context.warnings[:_MAX_WARNINGS])}",
            "Review diff:",
            _truncate_text(
                diff_context.review_diff or diff_context.raw_diff or "(empty diff)",
                _MAX_DIFF_CHARS,
            ),
        ]
    )


def _format_changed_file(item: Any) -> str:
    suffix = ""
    if item.change_type != "modified":
        suffix = f" ({item.change_type})"
    return f"{item.path}{suffix}"


def _compact_evidence_bundle(evidence_bundle: EvidenceBundle | None) -> EvidenceBundle | dict[str, Any]:
    if evidence_bundle is None:
        return {}
    return evidence_bundle


def _json_fragment(value: Any) -> str:
    compacted = _compact_value(value)
    return "```json\n" + json.dumps(compacted, indent=2, sort_keys=True) + "\n```"


def _compact_value(value: Any) -> Any:
    return _prune_empty(_compact_model(value))


def _compact_model(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _compact_model(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        return {str(key): _compact_model(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return _compact_sequence(value)
    if isinstance(value, str):
        return _truncate_text(value, _MAX_TEXT_CHARS)
    return value


def _compact_sequence(items: Sequence[Any]) -> list[Any]:
    limit = _MAX_EVIDENCE_ITEMS
    compacted = [_compact_model(item) for item in items[:limit]]
    omitted = len(items) - len(compacted)
    if omitted > 0:
        compacted.append({"omitted_count": omitted})
    return compacted


def _prune_empty(value: Any) -> Any:
    if isinstance(value, dict):
        pruned = {key: _prune_empty(item) for key, item in value.items()}
        return {
            key: item
            for key, item in pruned.items()
            if item not in (None, "", [], {})
        }
    if isinstance(value, list):
        return [_prune_empty(item) for item in value]
    return value


def _truncate_text(value: str, max_chars: int) -> str:
    if len(value) <= max_chars:
        return value
    omitted = len(value) - max_chars
    return f"{value[:max_chars].rstrip()}\n... [truncated {omitted} chars]"
