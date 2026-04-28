"""Shared contracts for the supported LangGraph review runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext
from commitsentinel.models.evidence import EvidenceBundle


@dataclass(slots=True)
class ReviewInputs:
    diff_context: DiffContext
    config: SentinelConfig
    llm: object | None
    evidence_bundle: EvidenceBundle | None = None


SpecialistRunner = Callable[[ReviewInputs], object]
