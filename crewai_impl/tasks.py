"""Historical CrewAI task descriptions kept only as legacy reference."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CrewTaskDefinition:
    agent_name: str
    description: str
    expected_output: str
    async_execution: bool = True


CREW_TASK_DEFINITIONS = [
    CrewTaskDefinition(
        agent_name="logic_auditor",
        description="Audit the diff for control-flow, branching, and semantic logic errors.",
        expected_output="Structured LogicFindings JSON.",
    ),
    CrewTaskDefinition(
        agent_name="hallucination_hunter",
        description="Validate imports, signatures, and APIs against the local environment.",
        expected_output="Structured HallucinationFindings JSON.",
    ),
    CrewTaskDefinition(
        agent_name="security_scanner",
        description="Scan the diff for vulnerabilities, injection risks, and exposed secrets.",
        expected_output="Structured SecurityFindings JSON.",
    ),
    CrewTaskDefinition(
        agent_name="consistency_checker",
        description="Compare the diff with local naming, logging, and architecture conventions.",
        expected_output="Structured ConsistencyFindings JSON.",
    ),
    CrewTaskDefinition(
        agent_name="test_coverage_assessor",
        description="Assess coverage gaps for new functions and risky error paths.",
        expected_output="Structured TestCoverageFindings JSON.",
    ),
]
