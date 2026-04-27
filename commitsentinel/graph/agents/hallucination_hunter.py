"""Hallucination hunter agent."""

from __future__ import annotations

from statistics import mean

from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.base import invoke_structured_model, make_issue, merge_warning_lists, summarize_diff_context
from commitsentinel.models.findings import HallucinatedCall, HallucinationFindings, Severity
from commitsentinel.tools import (
    check_attribute_access,
    check_imports,
    validate_function_signatures,
)


def run_hallucination_hunter(review_inputs: ReviewInputs) -> HallucinationFindings:
    diff_context = review_inputs.diff_context
    suspicious_patterns = []
    hallucinated_apis: list[HallucinatedCall] = []
    warnings: list[str] = []

    for changed_file in diff_context.changed_files:
        if not changed_file.is_python or not changed_file.has_post_image:
            continue
        code = changed_file.full_new_content or "\n".join(changed_file.additions)

        import_report = check_imports(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )
        signature_report = validate_function_signatures(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )
        attribute_report = check_attribute_access(
            code,
            diff_context.project_root,
            file_path=changed_file.path,
        )
        warnings.extend(import_report.warnings)
        warnings.extend(signature_report.warnings)
        warnings.extend(attribute_report.warnings)

        for issue in import_report.missing_modules:
            suspicious_patterns.append(
                make_issue(
                    file=changed_file.path,
                    line=issue.line,
                    category="missing_import",
                    description=f"Import `{issue.module}` could not be resolved in this environment.",
                    severity=Severity.HIGH,
                    agent="hallucination_hunter",
                )
            )
        for problem in signature_report.problems:
            hallucinated_apis.append(
                HallucinatedCall(
                    file=changed_file.path,
                    line=problem.line,
                    symbol=problem.symbol,
                    reason=problem.reason,
                    suggested_signature=problem.signature,
                )
            )
        for problem in attribute_report.problems:
            hallucinated_apis.append(
                HallucinatedCall(
                    file=changed_file.path,
                    line=problem.line,
                    symbol=problem.symbol,
                    reason=problem.reason,
                )
            )

    base = HallucinationFindings(
        hallucinated_apis=hallucinated_apis,
        suspicious_patterns=suspicious_patterns,
        confidence=round(min(1.0, 0.35 + (0.12 * (len(hallucinated_apis) + len(suspicious_patterns)))), 2),
        summary="Flagged imports and API usage that do not line up with the local environment."
        if hallucinated_apis or suspicious_patterns
        else "No obvious hallucinated APIs were detected from static inspection.",
        warnings=merge_warning_lists(diff_context.warnings, warnings),
    )

    prompt = (
        "You are the CommitSentinel Hallucination Hunter.\n"
        "Inspect the diff for invented APIs, impossible imports, or incorrect signatures.\n"
        "Stay within runtime-compatibility concerns; do not report generic security issues.\n"
        "Return JSON matching the HallucinationFindings schema.\n\n"
        f"{summarize_diff_context(diff_context)}\n\n"
        f"Static evidence: {base.model_dump_json(indent=2)}"
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        HallucinationFindings,
        require_success=review_inputs.config.review.require_live_llm,
        failure_context="Hallucination Hunter LLM call",
    )
    if llm_result.result is None:
        return base.model_copy(update={"warnings": merge_warning_lists(base.warnings, llm_result.warnings)})

    return HallucinationFindings(
        hallucinated_apis=[*base.hallucinated_apis, *llm_result.result.hallucinated_apis],
        suspicious_patterns=[*base.suspicious_patterns, *llm_result.result.suspicious_patterns],
        confidence=round(mean([base.confidence, llm_result.result.confidence]), 2),
        summary=llm_result.result.summary or base.summary,
        warnings=merge_warning_lists(base.warnings, llm_result.warnings, llm_result.result.warnings),
    )
