"""Historical compatibility code for the retired CrewAI experiment."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from commitsentinel.errors import ConfigurationError
from commitsentinel.graph.contracts import ReviewInputs, SpecialistRunner
from commitsentinel.models.findings import AllFindings


def _run_with_executor(runners: dict[str, SpecialistRunner], review_inputs: ReviewInputs) -> dict[str, object]:
    with ThreadPoolExecutor(max_workers=len(runners)) as executor:
        future_map = {
            name: executor.submit(runner, review_inputs)
            for name, runner in runners.items()
        }
        return {name: future.result() for name, future in future_map.items()}


def orchestrate_specialists(
    review_inputs: ReviewInputs,
    *,
    runners: dict[str, SpecialistRunner] | None = None,
) -> AllFindings:
    if runners is None:
        raise ConfigurationError(
            "Legacy CrewAI compatibility helpers are archival only. Pass an explicit runner map if you are "
            "inspecting historical behavior; do not treat this module as a supported orchestration path."
        )
    active_runners = runners
    results = (
        _run_with_executor(active_runners, review_inputs)
        if review_inputs.config.review.parallel_agents
        else {name: runner(review_inputs) for name, runner in active_runners.items()}
    )
    return AllFindings(
        logic_findings=results.get("logic_findings"),
        hallucination_findings=results.get("hallucination_findings"),
        security_findings=results.get("security_findings"),
        consistency_findings=results.get("consistency_findings"),
        test_coverage_findings=results.get("test_coverage_findings"),
    )
