"""Historical CrewAI role definitions kept only as legacy reference."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CrewAgentDefinition:
    name: str
    role: str
    goal: str
    backstory: str


CREW_AGENT_DEFINITIONS = [
    CrewAgentDefinition(
        name="logic_auditor",
        role="Logic Auditor",
        goal="Find semantic and control-flow regressions in a Python diff.",
        backstory="Specializes in edge cases, branching logic, and brittle assumptions.",
    ),
    CrewAgentDefinition(
        name="hallucination_hunter",
        role="Hallucination Hunter",
        goal="Catch invented APIs, bad imports, and impossible signatures.",
        backstory="Focuses on whether generated code matches the actual runtime environment.",
    ),
    CrewAgentDefinition(
        name="security_scanner",
        role="Security Scanner",
        goal="Detect vulnerabilities and secret exposure in the diff.",
        backstory="Treats new code as hostile until it proves otherwise.",
    ),
    CrewAgentDefinition(
        name="consistency_checker",
        role="Consistency Checker",
        goal="Compare the diff against local conventions and architecture patterns.",
        backstory="Looks for code that feels unlike the rest of the repository.",
    ),
    CrewAgentDefinition(
        name="test_coverage_assessor",
        role="Test Coverage Assessor",
        goal="Identify new logic that lacks meaningful tests.",
        backstory="Focuses on error paths, edge cases, and missing safety nets.",
    ),
    CrewAgentDefinition(
        name="verdict_agent",
        role="Verdict Agent",
        goal="Aggregate findings into a prioritized final review verdict.",
        backstory="Produces an actionable report and pass/fail outcome.",
    ),
]
