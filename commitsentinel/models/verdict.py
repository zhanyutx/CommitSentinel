"""Verdict schema."""

from __future__ import annotations

from pydantic import BaseModel, Field

from commitsentinel.models.findings import AllFindings, Issue


class VerdictReport(BaseModel):
    review_mode: str = "live-llm"
    overall_score: float
    severity_label: str
    priority_findings: list[Issue] = Field(default_factory=list)
    full_findings: AllFindings
    recommended_actions: list[str] = Field(default_factory=list)
    review_passed: bool
    tooling_warnings: list[str] = Field(default_factory=list)
    analysis_notes: list[str] = Field(default_factory=list)
    human_context: list[str] = Field(default_factory=list)
    engine: str = "langgraph"
    stage2_ran: bool = False
    stage2_reason: str | None = None
    escalation_triggers: list[str] = Field(default_factory=list)
    escalation_focus_files: list[str] = Field(default_factory=list)
    escalation_focus_symbols: list[str] = Field(default_factory=list)
    deep_dive_summary: str = ""
    deep_dive_confirmed_findings: list[Issue] = Field(default_factory=list)
    deep_dive_trace: list[str] = Field(default_factory=list)
    deep_dive_uncertainties: list[str] = Field(default_factory=list)
    deep_dive_downgraded_findings: list[str] = Field(default_factory=list)
    deep_dive_reproduction_hints: list[str] = Field(default_factory=list)
    deep_dive_suggested_tests: list[str] = Field(default_factory=list)
    deep_dive_suggested_fixes: list[str] = Field(default_factory=list)
