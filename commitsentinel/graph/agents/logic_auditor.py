"""Logic auditor agent."""

from __future__ import annotations

import re
from statistics import mean

from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.base import (
    invoke_structured_model,
    make_issue,
    merge_warning_lists,
    severity_from_code,
    summarize_diff_context,
)
from commitsentinel.models.findings import LogicFindings, Severity
from commitsentinel.tools import execute_pylint, run_ast_analysis


def _lookup_added_line(changed_file, line_number: int | None) -> str:
    if line_number is None:
        return ""
    for added_line_number, line in zip(changed_file.added_line_numbers, changed_file.additions):
        if added_line_number == line_number:
            return line.strip()
    return ""


def run_logic_auditor(review_inputs: ReviewInputs) -> LogicFindings:
    diff_context = review_inputs.diff_context
    warnings: list[str] = []
    issues = []

    for changed_file in diff_context.changed_files:
        if not changed_file.is_python or not changed_file.has_post_image:
            continue
        code = changed_file.full_new_content or "\n".join(changed_file.additions)
        ast_report = run_ast_analysis(code)
        warnings.extend(ast_report.warnings)

        if ast_report.branch_count > 0 and ast_report.exception_handlers == 0:
            issues.append(
                make_issue(
                    file=changed_file.path,
                    line=changed_file.added_line_numbers[0] if changed_file.added_line_numbers else None,
                    category="missing_error_handling",
                    description="New branching logic was added without any visible exception handling.",
                    severity=Severity.MEDIUM,
                    agent="logic_auditor",
                )
            )

        normalized_additions = [line.strip().replace(" ", "") for line in changed_file.additions]
        for index, normalized in enumerate(normalized_additions):
            if "=" not in normalized or "abs(" not in normalized:
                continue
            target, expression = normalized.split("=", 1)
            if expression != f"abs({target})":
                continue
            window = normalized_additions[max(0, index - 2) : index + 1]
            if not any(re.search(rf"if{re.escape(target)}<0:", item) for item in window):
                continue
            issues.append(
                make_issue(
                    file=changed_file.path,
                    line=changed_file.added_line_numbers[index] if index < len(changed_file.added_line_numbers) else None,
                    category="input_validation_regression",
                    description=(
                        f"Input `{target}` is now normalized with `{changed_file.additions[index].strip()}` "
                        "instead of failing fast on invalid values."
                    ),
                    severity=Severity.HIGH,
                    agent="logic_auditor",
                    evidence=[changed_file.additions[index].strip()],
                )
            )

        if review_inputs.config.tools.pylint_enabled and changed_file.full_new_content:
            lint_report = execute_pylint(
                diff_context.project_root / changed_file.path,
                deleted=changed_file.is_deleted,
            )
            warnings.extend(lint_report.warnings)
            warnings.extend(lint_report.analysis_notes)
            for message in lint_report.messages:
                source_line = _lookup_added_line(changed_file, message.line)
                evidence = [item for item in (message.message_id, message.symbol, source_line) if item]
                issues.append(
                    make_issue(
                        file=changed_file.path,
                        line=message.line,
                        category="pylint_logic",
                        description=message.message,
                        severity=severity_from_code(message.message_id),
                        agent="logic_auditor",
                        evidence=evidence,
                    )
                )

    base = LogicFindings(
        issues=issues,
        confidence=round(min(1.0, 0.35 + (0.1 * len(issues))), 2),
        summary="Flagged potential logic risks from AST structure and lint evidence."
        if issues
        else "No obvious logic regressions detected from AST and lint evidence.",
        warnings=merge_warning_lists(diff_context.warnings, warnings),
    )

    prompt = (
        "You are the CommitSentinel Logic Auditor.\n"
        "Review the diff and tool evidence for semantic or control-flow problems.\n"
        "Do not restate standalone security findings unless you can tie them to logic-specific evidence such as "
        "removed validation, missing guards, exception flow, or linter evidence.\n"
        "Return JSON matching the LogicFindings schema.\n\n"
        f"{summarize_diff_context(diff_context)}\n\n"
        f"Preliminary findings: {base.model_dump_json(indent=2)}"
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        LogicFindings,
        require_success=review_inputs.config.review.require_live_llm,
        failure_context="Logic Auditor LLM call",
    )
    if llm_result.result is None:
        return base.model_copy(update={"warnings": merge_warning_lists(base.warnings, llm_result.warnings)})

    merged_issues = [*base.issues, *llm_result.result.issues]
    merged_warnings = merge_warning_lists(base.warnings, llm_result.warnings, llm_result.result.warnings)
    confidence = round(mean([base.confidence, llm_result.result.confidence]), 2)
    return LogicFindings(
        issues=merged_issues,
        confidence=confidence,
        summary=llm_result.result.summary or base.summary,
        warnings=merged_warnings,
    )
