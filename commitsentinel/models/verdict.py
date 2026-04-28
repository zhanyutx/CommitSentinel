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
