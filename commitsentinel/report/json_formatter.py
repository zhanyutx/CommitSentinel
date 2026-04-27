"""JSON formatter."""

from __future__ import annotations

from commitsentinel.models.verdict import VerdictReport


def format_json(report: VerdictReport) -> str:
    return report.model_dump_json(indent=2)
