"""Markdown report formatter."""

from __future__ import annotations

from commitsentinel.models.verdict import VerdictReport
from commitsentinel.verdict_utils import PRIORITY_SECTION_TITLES, group_priority_findings


def _format_list(values: list[str]) -> str:
    return ", ".join(values) if values else "None."


def _format_optional(value: str | None) -> str:
    return value if value else "None."


def format_markdown(report: VerdictReport) -> str:
    lines = [
        "# CommitSentinel Report",
        "",
        f"- Engine: `{report.engine}`",
        f"- Review Mode: `{report.review_mode}`",
        f"- Score: `{report.overall_score}`",
        f"- Severity: `{report.severity_label}`",
        f"- Passed: `{report.review_passed}`",
        "",
        "## Stage 2 / Escalation",
        "",
        f"- stage2_ran={report.stage2_ran}",
        f"- stage2_reason={_format_optional(report.stage2_reason)}",
        f"- triggers={_format_list(report.escalation_triggers)}",
        f"- focus_files={_format_list(report.escalation_focus_files)}",
        f"- focus_symbols={_format_list(report.escalation_focus_symbols)}",
        f"- deep_dive_summary={_format_optional(report.deep_dive_summary)}",
        f"- deep_dive_trace={_format_list(report.deep_dive_trace)}",
        f"- deep_dive_uncertainties={_format_list(report.deep_dive_uncertainties)}",
        f"- deep_dive_downgraded_findings={_format_list(report.deep_dive_downgraded_findings)}",
        "",
    ]

    if report.priority_findings:
        for section, issues in group_priority_findings(report.priority_findings):
            lines.extend([f"## {PRIORITY_SECTION_TITLES[section]}", ""])
            for issue in issues:
                location = f"{issue.file}:{issue.line}" if issue.line else issue.file
                agents = ", ".join([issue.agent, *issue.related_agents]).strip(", ")
                suffix = f" _(agents: {agents})_" if agents else ""
                lines.append(f"- **{issue.severity.value}** `{location}` `{issue.category}`: {issue.description}{suffix}")
                lines.append(
                    "  Provenance: "
                    f"confidence={issue.confidence}; "
                    f"source={issue.source}; "
                    f"evidence_type={_format_list(issue.evidence_type)}"
                )
                lines.append(f"  Suggested fix: {_format_optional(issue.suggested_fix)}")
                lines.append(f"  Suggested tests: {_format_list(issue.suggested_tests)}")
                lines.append(f"  Uncertainty: {_format_optional(issue.uncertainty)}")
                if issue.evidence:
                    lines.append(f"  Evidence: {', '.join(issue.evidence[:3])}")
    else:
        lines.extend(["## Priority Findings", "", "- No priority findings."])

    lines.extend(["", "## Recommended Actions", ""])
    for action in report.recommended_actions:
        lines.append(f"- {action}")

    lines.extend(["", "## Tooling Warnings", ""])
    if report.tooling_warnings:
        for warning in report.tooling_warnings:
            lines.append(f"- {warning}")
    else:
        lines.append("- None.")

    lines.extend(["", "## Analysis Notes", ""])
    if report.analysis_notes:
        for note in report.analysis_notes:
            lines.append(f"- {note}")
    else:
        lines.append("- None.")

    if report.human_context:
        lines.extend(["", "## Human Context", ""])
        for note in report.human_context:
            lines.append(f"- {note}")

    return "\n".join(lines) + "\n"
