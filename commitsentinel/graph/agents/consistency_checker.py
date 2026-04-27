"""Consistency checker agent."""

from __future__ import annotations

import ast
from statistics import mean

from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.base import invoke_structured_model, make_issue, merge_warning_lists, summarize_diff_context
from commitsentinel.models.findings import ConsistencyFindings, Severity
from commitsentinel.tools import extract_naming_patterns, sample_codebase_context


def _is_snake_case(name: str) -> bool:
    return name.lower() == name and ("_" in name or name.isidentifier())


def _is_pascal_case(name: str) -> bool:
    return name[:1].isupper() and "_" not in name


def run_consistency_checker(review_inputs: ReviewInputs) -> ConsistencyFindings:
    diff_context = review_inputs.diff_context
    context = sample_codebase_context(diff_context.project_root)
    naming = extract_naming_patterns(diff_context.project_root)
    style_violations = []
    pattern_conflicts = []

    for changed_file in diff_context.changed_files:
        if not changed_file.is_python or not changed_file.has_post_image:
            continue
        code = changed_file.full_new_content or "\n".join(changed_file.additions)
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if naming.dominant_function_style == "snake_case" and not _is_snake_case(node.name):
                    style_violations.append(
                        make_issue(
                            file=changed_file.path,
                            line=node.lineno,
                            category="naming_style",
                            description=f"Function `{node.name}` does not match the dominant snake_case style.",
                            severity=Severity.LOW,
                            agent="consistency_checker",
                            evidence=[naming.dominant_function_style],
                        )
                    )
            elif isinstance(node, ast.ClassDef):
                if naming.dominant_class_style == "PascalCase" and not _is_pascal_case(node.name):
                    style_violations.append(
                        make_issue(
                            file=changed_file.path,
                            line=node.lineno,
                            category="class_style",
                            description=f"Class `{node.name}` does not match the dominant PascalCase style.",
                            severity=Severity.LOW,
                            agent="consistency_checker",
                            evidence=[naming.dominant_class_style],
                        )
                    )

        if any("print(" in line for line in changed_file.additions):
            pattern_conflicts.append(
                make_issue(
                    file=changed_file.path,
                    line=changed_file.added_line_numbers[0] if changed_file.added_line_numbers else None,
                    category="logging_pattern",
                    description="New code uses print() directly; review whether the project expects structured logging.",
                    severity=Severity.LOW,
                    agent="consistency_checker",
                )
            )

    base = ConsistencyFindings(
        style_violations=style_violations,
        pattern_conflicts=pattern_conflicts,
        confidence=round(min(1.0, 0.3 + (0.08 * (len(style_violations) + len(pattern_conflicts)))), 2),
        summary="The diff introduces code that appears inconsistent with local naming or logging conventions."
        if style_violations or pattern_conflicts
        else "No obvious convention mismatches were detected.",
        warnings=merge_warning_lists(
            diff_context.warnings,
            naming.warnings,
            [f"Sampled {len(context.sampled_files)} files for style context."],
        ),
    )

    prompt = (
        "You are the CommitSentinel Consistency Checker.\n"
        "Compare the diff against local conventions and return JSON matching the ConsistencyFindings schema.\n"
        "Do not restate security or logic findings unless the convention mismatch itself is the evidence.\n\n"
        f"{summarize_diff_context(diff_context)}\n\n"
        f"Codebase context: {context.model_dump_json(indent=2)}\n"
        f"Naming patterns: {naming.model_dump_json(indent=2)}\n"
        f"Preliminary findings: {base.model_dump_json(indent=2)}"
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        ConsistencyFindings,
        require_success=review_inputs.config.review.require_live_llm,
        failure_context="Consistency Checker LLM call",
    )
    if llm_result.result is None:
        return base.model_copy(update={"warnings": merge_warning_lists(base.warnings, llm_result.warnings)})

    return ConsistencyFindings(
        style_violations=[*base.style_violations, *llm_result.result.style_violations],
        pattern_conflicts=[*base.pattern_conflicts, *llm_result.result.pattern_conflicts],
        confidence=round(mean([base.confidence, llm_result.result.confidence]), 2),
        summary=llm_result.result.summary or base.summary,
        warnings=merge_warning_lists(base.warnings, llm_result.warnings, llm_result.result.warnings),
    )
