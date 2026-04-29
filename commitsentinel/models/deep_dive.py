"""Stage 2 deep-dive review schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field

from commitsentinel.models.findings import Issue


class DeepDiveFindings(BaseModel):
    focus_files: list[str] = Field(default_factory=list)
    focus_symbols: list[str] = Field(default_factory=list)
    root_cause_hypothesis: str = ""
    confirmed_findings: list[Issue] = Field(default_factory=list)
    downgraded_findings: list[str] = Field(default_factory=list)
    cross_file_trace: list[str] = Field(default_factory=list)
    reproduction_hints: list[str] = Field(default_factory=list)
    suggested_tests: list[str] = Field(default_factory=list)
    suggested_fixes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
