"""Escalation gate schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


STAGE2_PENDING_REASON = "pending_deep_dive_not_implemented"


class EscalationDecision(BaseModel):
    should_escalate: bool = False
    reason: str = ""
    focus_files: list[str] = Field(default_factory=list)
    focus_symbols: list[str] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
