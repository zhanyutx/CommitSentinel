"""Shared specialist catalog for the native LangGraph review engine."""

from __future__ import annotations

from dataclasses import dataclass

from commitsentinel.graph.contracts import SpecialistRunner
from commitsentinel.graph.agents.consistency_checker import run_consistency_checker
from commitsentinel.graph.agents.hallucination_hunter import run_hallucination_hunter
from commitsentinel.graph.agents.logic_auditor import run_logic_auditor
from commitsentinel.graph.agents.security_scanner import run_security_scanner
from commitsentinel.graph.agents.test_coverage_assessor import run_test_coverage_assessor


@dataclass(frozen=True, slots=True)
class SpecialistDefinition:
    node_name: str
    findings_key: str
    runner: SpecialistRunner


SPECIALIST_DEFINITIONS: tuple[SpecialistDefinition, ...] = (
    SpecialistDefinition(
        node_name="logic_auditor",
        findings_key="logic_findings",
        runner=run_logic_auditor,
    ),
    SpecialistDefinition(
        node_name="hallucination_hunter",
        findings_key="hallucination_findings",
        runner=run_hallucination_hunter,
    ),
    SpecialistDefinition(
        node_name="security_scanner",
        findings_key="security_findings",
        runner=run_security_scanner,
    ),
    SpecialistDefinition(
        node_name="consistency_checker",
        findings_key="consistency_findings",
        runner=run_consistency_checker,
    ),
    SpecialistDefinition(
        node_name="test_coverage_assessor",
        findings_key="test_coverage_findings",
        runner=run_test_coverage_assessor,
    ),
)


def specialist_runner_map() -> dict[str, SpecialistRunner]:
    return {definition.findings_key: definition.runner for definition in SPECIALIST_DEFINITIONS}
