"""Shared contracts for the supported LangGraph review runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext


@dataclass(slots=True)
class ReviewInputs:
    diff_context: DiffContext
    config: SentinelConfig
    llm: object | None


SpecialistRunner = Callable[[ReviewInputs], object]
