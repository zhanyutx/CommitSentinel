from __future__ import annotations

import pytest

from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.diff.models import DiffContext
from commitsentinel.errors import ConfigurationError
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.models.findings import (
    AllFindings,
    ConsistencyFindings,
    HallucinationFindings,
    LogicFindings,
    SecurityFindings,
    TestCoverageFindings as CoverageFindingsModel,
)
from crewai_impl.compat import orchestrate_specialists


def test_orchestrate_specialists_requires_explicit_runner_map(tmp_path) -> None:
    review_inputs = ReviewInputs(
        diff_context=DiffContext(project_root=tmp_path),
        config=DEFAULT_CONFIG,
        llm=None,
    )

    with pytest.raises(ConfigurationError):
        orchestrate_specialists(review_inputs)


def test_orchestrate_specialists_accepts_explicit_legacy_runner_map(tmp_path) -> None:
    review_inputs = ReviewInputs(
        diff_context=DiffContext(project_root=tmp_path),
        config=DEFAULT_CONFIG,
        llm=None,
    )

    findings = orchestrate_specialists(
        review_inputs,
        runners={
            "logic_findings": lambda _inputs: LogicFindings(summary="logic"),
            "hallucination_findings": lambda _inputs: HallucinationFindings(summary="hallucination"),
            "security_findings": lambda _inputs: SecurityFindings(summary="security"),
            "consistency_findings": lambda _inputs: ConsistencyFindings(summary="consistency"),
            "test_coverage_findings": lambda _inputs: CoverageFindingsModel(summary="coverage"),
        },
    )

    assert findings == AllFindings(
        logic_findings=LogicFindings(summary="logic"),
        hallucination_findings=HallucinationFindings(summary="hallucination"),
        security_findings=SecurityFindings(summary="security"),
        consistency_findings=ConsistencyFindings(summary="consistency"),
        test_coverage_findings=CoverageFindingsModel(summary="coverage"),
    )
