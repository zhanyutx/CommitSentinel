"""Legacy CrewAI adapter prototype retained only as historical reference."""

from __future__ import annotations

from rich.console import Console

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext
from commitsentinel.errors import ConfigurationError
from commitsentinel.models.verdict import VerdictReport


class CrewAIReviewEngine:
    """Retired CrewAI adapter.

    This class remains only so historical imports fail with a clear message.
    """

    name = "crewai"

    def __init__(self, llm: object | None = None) -> None:
        self.llm = llm

    def run_review(
        self,
        *,
        diff_context: DiffContext,
        config: SentinelConfig,
        interactive: bool,
        console: Console | None = None,
    ) -> VerdictReport:
        raise ConfigurationError(
            "Engine `crewai` is no longer supported. CommitSentinel is LangGraph-only; any "
            "`crewai_impl/` code is retained only as historical reference."
        )
