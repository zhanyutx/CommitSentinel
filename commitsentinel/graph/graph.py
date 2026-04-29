"""Native LangGraph review engine."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from rich.console import Console

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext
from commitsentinel.errors import ConfigurationError, EngineUnavailableError
from commitsentinel.graph.checkpoints import LangGraphRunStore
from commitsentinel.graph.agents.deep_dive import run_deep_dive
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.specialists import SPECIALIST_DEFINITIONS, SpecialistDefinition
from commitsentinel.graph.nodes.evidence import evidence_collection_node
from commitsentinel.graph.nodes.escalation import escalation_gate_node
from commitsentinel.graph.nodes.human_loop import (
    HumanInterruptPayload,
    HumanResumeAction,
    human_in_the_loop_node,
    prompt_for_human_action,
)
from commitsentinel.graph.nodes.verdict import build_verdict
from commitsentinel.graph.state import (
    CommitSentinelState,
    build_initial_state,
    collect_findings_from_state,
    deserialize_config,
    deserialize_deep_dive_findings,
    deserialize_diff_context,
    deserialize_evidence_bundle,
    deserialize_escalation_decision,
    deserialize_overrides,
    deserialize_verdict,
    serialize_model,
)
from commitsentinel.models.verdict import VerdictReport


class LangGraphReviewEngine:
    """Review engine backed by a compiled native LangGraph StateGraph."""

    name = "langgraph"

    def __init__(self, llm: object | None = None) -> None:
        self.llm = llm
        self.last_run_id: str | None = None

    def run_review(
        self,
        *,
        diff_context: DiffContext,
        config: SentinelConfig,
        interactive: bool,
        console: Console | None = None,
        run_id: str | None = None,
    ) -> VerdictReport:
        if self.llm is None and not config.review.allow_tool_only_debug:
            raise ConfigurationError(
                "Live LLM review is required for formal review, but no LLM client is configured. "
                "Configure a live LLM or rerun with `--tool-only-debug` only to debug evidence collectors."
            )
        effective_interactive = interactive and config.review.enable_human_in_loop
        resolved_run_id = run_id or str(uuid4())
        self.last_run_id = resolved_run_id
        run_store = LangGraphRunStore(diff_context.project_root)
        run_store.create_run(run_id=resolved_run_id, interactive=effective_interactive)
        compiled = self._build_graph(checkpointer=run_store.build_checkpointer(resolved_run_id))
        initial_state = build_initial_state(
            diff_context=diff_context,
            config=config,
            interactive=effective_interactive,
            engine=self.name,
        )
        graph_config = self._graph_config(resolved_run_id)

        try:
            result = compiled.invoke(initial_state, config=graph_config)
            return self._drive_review_loop(
                compiled=compiled,
                result=result,
                graph_config=graph_config,
                run_store=run_store,
                run_id=resolved_run_id,
                interactive=effective_interactive,
                console=console,
            )
        except Exception as exc:
            if run_store.run_exists(resolved_run_id):
                run_store.update_run(
                    resolved_run_id,
                    status="failed",
                    interactive=effective_interactive,
                    latest_interrupt=None,
                    last_error=str(exc),
                )
            raise

    def resume_review(
        self,
        *,
        project_root: Path,
        run_id: str,
        interactive: bool,
        console: Console | None = None,
    ) -> VerdictReport:
        self.last_run_id = run_id
        run_store = LangGraphRunStore(project_root)
        run_record = run_store.load_run(run_id)
        effective_interactive = interactive and run_record.interactive
        compiled = self._build_graph(checkpointer=run_store.build_checkpointer(run_id))
        graph_config = self._graph_config(run_id)

        try:
            snapshot = compiled.get_state(config=graph_config)
        except ImportError as exc:  # pragma: no cover - exercised only when runtime is broken.
            raise EngineUnavailableError("langgraph is required for the native LangGraph engine.") from exc

        if not snapshot.values:
            raise ConfigurationError(
                f"LangGraph run `{run_id}` has no persisted checkpoint state yet and cannot be resumed."
            )
        stored_verdict = deserialize_verdict(snapshot.values.get("verdict"))
        if stored_verdict is not None and not snapshot.next:
            run_store.update_run(
                run_id,
                status="completed",
                interactive=run_record.interactive,
                latest_interrupt=None,
                last_error=None,
            )
            return stored_verdict

        try:
            result = compiled.invoke(None, config=graph_config)
            return self._drive_review_loop(
                compiled=compiled,
                result=result,
                graph_config=graph_config,
                run_store=run_store,
                run_id=run_id,
                interactive=effective_interactive,
                console=console,
            )
        except Exception as exc:
            run_store.update_run(
                run_id,
                status="failed",
                interactive=run_record.interactive,
                latest_interrupt=None,
                last_error=str(exc),
            )
            raise

    def _build_graph(self, *, checkpointer=None):
        try:
            from langgraph.checkpoint.memory import InMemorySaver
            from langgraph.graph import END, START, StateGraph
        except ImportError as exc:
            raise EngineUnavailableError("langgraph is required for the native LangGraph engine.") from exc

        builder = StateGraph(CommitSentinelState)
        builder.add_node("evidence_collection", evidence_collection_node)
        for specialist in SPECIALIST_DEFINITIONS:
            builder.add_node(
                specialist.node_name,
                self._make_specialist_node(specialist),
            )
        builder.add_node("escalation_gate", escalation_gate_node)
        builder.add_node("deep_dive", self._run_deep_dive_node)
        builder.add_node("human_in_the_loop", human_in_the_loop_node)
        builder.add_node("verdict", self._run_verdict_node)

        builder.add_edge(START, "evidence_collection")
        for specialist in SPECIALIST_DEFINITIONS:
            builder.add_edge("evidence_collection", specialist.node_name)
        builder.add_edge(
            [specialist.node_name for specialist in SPECIALIST_DEFINITIONS],
            "escalation_gate",
        )
        builder.add_conditional_edges(
            "escalation_gate",
            self._route_after_escalation,
            {
                "deep_dive": "deep_dive",
                "human_in_the_loop": "human_in_the_loop",
            },
        )
        builder.add_edge("deep_dive", "human_in_the_loop")
        builder.add_edge("verdict", END)
        return builder.compile(checkpointer=checkpointer or InMemorySaver())

    def _make_specialist_node(self, specialist: SpecialistDefinition):
        def node(state: CommitSentinelState):
            diff_context = deserialize_diff_context(state["diff_context"])
            config = deserialize_config(state["config"])
            evidence_bundle = deserialize_evidence_bundle(state.get("evidence_bundle"))
            findings = specialist.runner(
                ReviewInputs(
                    diff_context=diff_context,
                    config=config,
                    llm=self.llm,
                    evidence_bundle=evidence_bundle,
                )
            )
            return {specialist.findings_key: serialize_model(findings)}

        return node

    def _run_deep_dive_node(self, state: CommitSentinelState) -> CommitSentinelState:
        escalation_decision = deserialize_escalation_decision(state.get("escalation_decision"))
        if escalation_decision is None or not escalation_decision.should_escalate:
            return {"deep_dive_findings": None}

        diff_context = deserialize_diff_context(state["diff_context"])
        config = deserialize_config(state["config"])
        evidence_bundle = deserialize_evidence_bundle(state.get("evidence_bundle"))
        findings = collect_findings_from_state(state)
        deep_dive_findings = run_deep_dive(
            ReviewInputs(
                diff_context=diff_context,
                config=config,
                llm=self.llm,
                evidence_bundle=evidence_bundle,
            ),
            findings,
            escalation_decision,
        )
        return {"deep_dive_findings": serialize_model(deep_dive_findings)}

    def _run_verdict_node(self, state: CommitSentinelState) -> CommitSentinelState:
        findings = collect_findings_from_state(state)
        config = deserialize_config(state["config"])
        overrides = deserialize_overrides(state.get("human_overrides"))
        escalation_decision = deserialize_escalation_decision(state.get("escalation_decision"))
        deep_dive_findings = deserialize_deep_dive_findings(state.get("deep_dive_findings"))
        verdict = build_verdict(
            findings,
            config=config,
            overrides=overrides,
            engine=self.name,
            escalation_decision=escalation_decision,
            deep_dive_findings=deep_dive_findings,
        )
        return {"verdict": serialize_model(verdict)}

    @staticmethod
    def _route_after_escalation(state: CommitSentinelState) -> str:
        escalation_decision = deserialize_escalation_decision(state.get("escalation_decision"))
        if escalation_decision is not None and escalation_decision.should_escalate:
            return "deep_dive"
        return "human_in_the_loop"

    @staticmethod
    def _extract_interrupt_payload(result: dict) -> dict:
        interrupts = result.get("__interrupt__", [])
        if not interrupts:
            raise EngineUnavailableError("Graph reported an interrupt without payload.")
        payload = getattr(interrupts[0], "value", interrupts[0])
        if not isinstance(payload, dict):
            raise EngineUnavailableError("Unexpected interrupt payload type from LangGraph.")
        return payload

    @staticmethod
    def _graph_config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}}

    def _drive_review_loop(
        self,
        *,
        compiled,
        result: object,
        graph_config: dict,
        run_store: LangGraphRunStore,
        run_id: str,
        interactive: bool,
        console: Console | None,
    ) -> VerdictReport:
        try:
            from langgraph.types import Command
        except ImportError as exc:  # pragma: no cover - exercised only when runtime is broken.
            raise EngineUnavailableError("langgraph is required for the native LangGraph engine.") from exc

        while isinstance(result, dict) and "__interrupt__" in result:
            payload = HumanInterruptPayload.model_validate(self._extract_interrupt_payload(result))
            run_store.update_run(
                run_id,
                status="interrupted",
                interactive=interactive,
                latest_interrupt=payload.model_dump(mode="json"),
                last_error=None,
            )
            if console is not None:
                console.print(
                    f"[dim]LangGraph run id: {run_id}. Resume with `commitsentinel resume {run_id} --project-root "
                    f"{run_store.project_root}` if this session stops before you continue.[/dim]"
                )
            action = (
                prompt_for_human_action(payload, console=console)
                if interactive
                else HumanResumeAction(action="continue")
            )
            result = compiled.invoke(
                Command(resume=action.model_dump(mode="json")),
                config=graph_config,
            )

        if not isinstance(result, dict):
            raise EngineUnavailableError("LangGraph did not return a final graph state.")
        verdict = deserialize_verdict(result.get("verdict"))
        if verdict is None:
            raise EngineUnavailableError("LangGraph completed without producing a verdict.")
        run_store.update_run(
            run_id,
            status="completed",
            interactive=interactive,
            latest_interrupt=None,
            last_error=None,
        )
        return verdict
