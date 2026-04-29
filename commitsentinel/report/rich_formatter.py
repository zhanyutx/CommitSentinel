"""Rich output formatter."""

from __future__ import annotations

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from commitsentinel.models.findings import Severity
from commitsentinel.models.verdict import VerdictReport
from commitsentinel.verdict_utils import PRIORITY_SECTION_TITLES, group_priority_findings


def _severity_style(severity: str | Severity) -> str:
    normalized = str(severity)
    return {
        "Severity.CRITICAL": "bold red",
        "Severity.HIGH": "red",
        "Severity.MEDIUM": "yellow",
        "Severity.LOW": "cyan",
        "Severity.INFO": "dim",
        "CRITICAL": "bold red",
        "HIGH": "red",
        "MEDIUM": "yellow",
        "LOW": "cyan",
        "INFO": "dim",
    }.get(normalized, "white")


def render_rich(report: VerdictReport):
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold")
    summary.add_column()
    summary.add_row("Engine", report.engine)
    summary.add_row("Review Mode", report.review_mode)
    summary.add_row("Score", str(report.overall_score))
    summary.add_row("Severity", Text(report.severity_label, style=_severity_style(report.severity_label)))
    summary.add_row("Passed", str(report.review_passed))
    summary.add_row("Stage 2 Ran", str(report.stage2_ran))
    summary.add_row("Stage 2 Reason", report.stage2_reason or "None.")
    summary.add_row("Escalation Triggers", ", ".join(report.escalation_triggers) or "None.")
    summary.add_row("Deep-Dive Summary", report.deep_dive_summary or "None.")

    finding_blocks: list[Table] = []
    if report.priority_findings:
        for section, issues in group_priority_findings(report.priority_findings):
            findings_table = Table(title=PRIORITY_SECTION_TITLES[section], expand=True)
            findings_table.add_column("Severity", style="bold")
            findings_table.add_column("Location")
            findings_table.add_column("Agent")
            findings_table.add_column("Confidence")
            findings_table.add_column("Source")
            findings_table.add_column("Description")
            findings_table.add_column("Evidence")
            for issue in issues:
                description = issue.description
                if issue.suggested_fix:
                    description = f"{description}\nFix: {issue.suggested_fix}"
                findings_table.add_row(
                    Text(issue.severity.value, style=_severity_style(issue.severity)),
                    f"{issue.file}:{issue.line}" if issue.line else issue.file,
                    ", ".join([issue.agent, *issue.related_agents]).strip(", "),
                    issue.confidence,
                    issue.source,
                    description,
                    ", ".join(issue.evidence[:3]),
                )
            finding_blocks.append(findings_table)
    else:
        findings_table = Table(title="Priority Findings", expand=True)
        findings_table.add_column("Severity", style="bold")
        findings_table.add_column("Location")
        findings_table.add_column("Agent")
        findings_table.add_column("Confidence")
        findings_table.add_column("Source")
        findings_table.add_column("Description")
        findings_table.add_row("-", "-", "-", "-", "-", "No priority findings.")
        finding_blocks.append(findings_table)

    warnings = (
        "\n".join(f"- {warning}" for warning in report.tooling_warnings) if report.tooling_warnings else "None."
    )
    analysis_notes = (
        "\n".join(f"- {note}" for note in report.analysis_notes) if report.analysis_notes else "None."
    )
    actions = "\n".join(f"- {action}" for action in report.recommended_actions) if report.recommended_actions else "None."

    group_items = [Panel(summary, title="CommitSentinel"), *finding_blocks, Panel(actions, title="Recommended Actions")]
    if report.stage2_ran:
        deep_dive_lines = [
            f"Trace: {', '.join(report.deep_dive_trace) or 'None.'}",
            f"Downgraded: {', '.join(report.deep_dive_downgraded_findings) or 'None.'}",
            f"Uncertainties: {', '.join(report.deep_dive_uncertainties) or 'None.'}",
        ]
        group_items.append(Panel("\n".join(deep_dive_lines), title="Deep-Dive"))
    group_items.append(Panel(warnings, title="Tooling Warnings"))
    group_items.append(Panel(analysis_notes, title="Analysis Notes"))
    if report.human_context:
        group_items.append(Panel("\n".join(f"- {note}" for note in report.human_context), title="Human Context"))
    return Group(*group_items)


def export_rich_text(report: VerdictReport) -> str:
    console = Console(record=True, width=120)
    console.print(render_rich(report))
    return console.export_text()
