"""Test coverage assessor agent."""

from __future__ import annotations

from statistics import mean

from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.base import invoke_structured_model, make_issue, merge_warning_lists, summarize_diff_context
from commitsentinel.models.findings import Severity, TestCoverageFindings
from commitsentinel.tools import (
    assess_error_path_test_gap,
    changed_function_names_from_file,
    extract_new_functions,
    find_existing_tests,
    run_coverage_check,
)


def _test_expectation_notes(project_root, function_names: list[str]) -> list[str]:
    notes: list[str] = []
    if not function_names:
        return notes

    for path in project_root.rglob("test_*.py"):
        if not path.is_file() or ".venv" in path.parts or "__pycache__" in path.parts:
            continue
        try:
            lines = path.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            continue

        for function_name in function_names:
            for index, line in enumerate(lines):
                if function_name not in line:
                    continue
                context = "\n".join(lines[max(0, index - 4) : index + 5]).lower()
                if "valueerror" not in context and "should reject" not in context:
                    continue
                relative = str(path.relative_to(project_root))
                if "0 and 100" in context or "invalid percentages" in context:
                    note = (
                        f"Existing tests in {relative} expect `{function_name}` to reject percentages outside "
                        "`0 <= percent <= 100`."
                    )
                elif "negative quantity" in context:
                    note = f"Existing tests in {relative} expect `{function_name}` to reject negative quantity inputs."
                else:
                    note = f"Existing tests in {relative} expect `{function_name}` to raise `ValueError` on invalid input."
                if note not in notes:
                    notes.append(note)
                break
    return notes


def run_test_coverage_assessor(review_inputs: ReviewInputs) -> TestCoverageFindings:
    diff_context = review_inputs.diff_context
    new_functions = extract_new_functions(diff_context.raw_diff)
    function_names = [item.name for item in new_functions]
    changed_function_names: set[str] = set(function_names)
    for changed_file in diff_context.changed_files:
        if not changed_file.is_python or changed_file.is_deleted:
            continue
        changed_function_names.update(changed_function_names_from_file(changed_file))
    coverage_map = find_existing_tests(diff_context.project_root, function_names)
    changed_function_coverage = find_existing_tests(diff_context.project_root, sorted(changed_function_names))
    warnings = list(diff_context.warnings)
    edge_case_issues = []

    for changed_file in diff_context.changed_files:
        if not changed_file.is_python or changed_file.is_deleted:
            continue
        signal = assess_error_path_test_gap(changed_file, changed_function_coverage)
        if signal.eligible:
            function_text = ", ".join(f"`{name}`" for name in signal.function_names)
            edge_case_issues.append(
                make_issue(
                    file=changed_file.path,
                    line=signal.line,
                    category="missing_error_path_test",
                    description=(
                        f"Changed public error-path behavior in {function_text} without obvious targeted tests."
                    ),
                    severity=Severity.MEDIUM,
                    agent="test_coverage_assessor",
                    evidence=signal.evidence,
                )
            )

    coverage_summary = ""
    if review_inputs.config.tools.coverage_run_enabled:
        coverage_report = run_coverage_check(diff_context.project_root)
        warnings.extend(coverage_report.warnings)
        coverage_summary = coverage_report.summary

    warnings.extend(_test_expectation_notes(diff_context.project_root, sorted(changed_function_names)))

    base = TestCoverageFindings(
        untested_functions=coverage_map.missing,
        missing_edge_case_tests=edge_case_issues,
        coverage_delta_estimate=coverage_summary or ("likely negative" if coverage_map.missing else "neutral"),
        confidence=round(min(1.0, 0.3 + (0.1 * (len(coverage_map.missing) + len(edge_case_issues)))), 2),
        summary="Test coverage appears incomplete for new or riskier logic."
        if coverage_map.missing or edge_case_issues
        else "No obvious test coverage gaps were detected from static inspection.",
        warnings=warnings,
    )

    prompt = (
        "You are the CommitSentinel Test Coverage Assessor.\n"
        "Assess whether the diff introduces untested logic. Return JSON matching the TestCoverageFindings schema.\n\n"
        f"{summarize_diff_context(diff_context)}\n\n"
        f"Function extraction: {[item.model_dump() for item in new_functions]}\n"
        f"Coverage map: {coverage_map.model_dump_json(indent=2)}\n"
        f"Preliminary findings: {base.model_dump_json(indent=2)}"
    )
    llm_result = invoke_structured_model(
        review_inputs.llm,
        prompt,
        TestCoverageFindings,
        require_success=review_inputs.config.review.require_live_llm,
        failure_context="Test Coverage Assessor LLM call",
    )
    if llm_result.result is None:
        return base.model_copy(update={"warnings": merge_warning_lists(base.warnings, llm_result.warnings)})

    return TestCoverageFindings(
        untested_functions=[*base.untested_functions, *llm_result.result.untested_functions],
        missing_edge_case_tests=[*base.missing_edge_case_tests, *llm_result.result.missing_edge_case_tests],
        coverage_delta_estimate=llm_result.result.coverage_delta_estimate or base.coverage_delta_estimate,
        confidence=round(mean([base.confidence, llm_result.result.confidence]), 2),
        summary=llm_result.result.summary or base.summary,
        warnings=merge_warning_lists(base.warnings, llm_result.warnings, llm_result.result.warnings),
    )
