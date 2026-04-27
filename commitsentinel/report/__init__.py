"""Report formatters."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console

from commitsentinel.models.verdict import VerdictReport
from commitsentinel.report.json_formatter import format_json
from commitsentinel.report.markdown_formatter import format_markdown
from commitsentinel.report.rich_formatter import export_rich_text, render_rich


def render_to_console(report: VerdictReport, output_format: str, console: Console) -> None:
    if output_format == "rich":
        console.print(render_rich(report))
        return
    if output_format == "json":
        console.print(format_json(report))
        return
    console.print(format_markdown(report))


def serialize_report(report: VerdictReport, output_format: str) -> str:
    if output_format == "json":
        return format_json(report)
    if output_format == "markdown":
        return format_markdown(report)
    return export_rich_text(report)


def write_report(report: VerdictReport, output_format: str, destination: str | Path) -> None:
    path = Path(destination).expanduser().resolve()
    path.write_text(serialize_report(report, output_format))
