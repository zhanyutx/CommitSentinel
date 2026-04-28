"""Unified evidence schemas for tool output and reviewer inputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


EvidenceSeverity = Literal["critical", "high", "medium", "low", "info"]
EvidenceConfidence = Literal["high", "medium", "low"]


class ToolEvidence(BaseModel):
    source: str = "unknown"
    category: str = "general"
    file: str | None = None
    line: int | None = None
    symbol: str | None = None
    severity: EvidenceSeverity = "info"
    confidence: EvidenceConfidence = "medium"
    message: str = ""
    evidence: list[str] = Field(default_factory=list)
    raw_code: str | None = None
    url: str | None = None
    actionable: bool = True


class SymbolChange(BaseModel):
    file: str = ""
    symbol: str = ""
    kind: str = "unknown"
    change_type: str = "unknown"
    line: int | None = None
    signature_before: str | None = None
    signature_after: str | None = None
    notes: list[str] = Field(default_factory=list)


class BehaviorChange(BaseModel):
    file: str = ""
    symbol: str | None = None
    line: int | None = None
    change_type: str = "unknown"
    before: str | None = None
    after: str | None = None
    risk: str = ""
    confidence: EvidenceConfidence = "medium"


class CallsiteImpact(BaseModel):
    changed_symbol: str = ""
    caller_file: str = ""
    caller_line: int | None = None
    usage: str = ""
    risk: str = ""
    confidence: EvidenceConfidence = "medium"


class TestSignal(BaseModel):
    symbol: str | None = None
    file: str | None = None
    existing_tests: list[str] = Field(default_factory=list)
    missing_scenarios: list[str] = Field(default_factory=list)
    weak_assertions: list[str] = Field(default_factory=list)


class EvidenceBundle(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    tool_evidence: list[ToolEvidence] = Field(default_factory=list)
    symbol_changes: list[SymbolChange] = Field(default_factory=list)
    behavior_changes: list[BehaviorChange] = Field(default_factory=list)
    callsite_impacts: list[CallsiteImpact] = Field(default_factory=list)
    test_signals: list[TestSignal] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
