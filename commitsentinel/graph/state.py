"""LangGraph state schema and serialization helpers."""

from __future__ import annotations

from typing import Any, TypedDict

from pydantic import BaseModel

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext
from commitsentinel.models.deep_dive import DeepDiveFindings
from commitsentinel.models.evidence import EvidenceBundle
from commitsentinel.models.escalation import EscalationDecision
from commitsentinel.models.findings import (
    AllFindings,
    ConsistencyFindings,
    HallucinationFindings,
    LogicFindings,
    Override,
    SecurityFindings,
    TestCoverageFindings,
)
from commitsentinel.models.verdict import VerdictReport


SerializedModel = dict[str, Any]


class CommitSentinelState(TypedDict, total=False):
    diff_text: str
    diff_context: SerializedModel
    project_root: str
    config: SerializedModel
    interactive: bool
    engine: str
    logic_findings: SerializedModel | None
    hallucination_findings: SerializedModel | None
    security_findings: SerializedModel | None
    consistency_findings: SerializedModel | None
    test_coverage_findings: SerializedModel | None
    evidence_bundle: SerializedModel | None
    escalation_decision: SerializedModel | None
    deep_dive_findings: SerializedModel | None
    human_overrides: list[SerializedModel] | None
    verdict: SerializedModel | None


def serialize_model(model: BaseModel | None) -> SerializedModel | None:
    if model is None:
        return None
    return model.model_dump(mode="json")


def deserialize_diff_context(payload: SerializedModel) -> DiffContext:
    return DiffContext.model_validate(payload)


def deserialize_config(payload: SerializedModel) -> SentinelConfig:
    return SentinelConfig.model_validate(payload)


def deserialize_overrides(payload: list[SerializedModel] | None) -> list[Override]:
    return [Override.model_validate(item) for item in payload or []]


def deserialize_evidence_bundle(payload: SerializedModel | None) -> EvidenceBundle | None:
    if payload is None:
        return None
    return EvidenceBundle.model_validate(payload)


def deserialize_escalation_decision(payload: SerializedModel | None) -> EscalationDecision | None:
    if payload is None:
        return None
    return EscalationDecision.model_validate(payload)


def deserialize_deep_dive_findings(payload: SerializedModel | None) -> DeepDiveFindings | None:
    if payload is None:
        return None
    return DeepDiveFindings.model_validate(payload)


def deserialize_verdict(payload: SerializedModel | None) -> VerdictReport | None:
    if payload is None:
        return None
    return VerdictReport.model_validate(payload)


def collect_findings_from_state(state: CommitSentinelState) -> AllFindings:
    return AllFindings(
        logic_findings=_deserialize_optional(state.get("logic_findings"), LogicFindings),
        hallucination_findings=_deserialize_optional(
            state.get("hallucination_findings"),
            HallucinationFindings,
        ),
        security_findings=_deserialize_optional(state.get("security_findings"), SecurityFindings),
        consistency_findings=_deserialize_optional(
            state.get("consistency_findings"),
            ConsistencyFindings,
        ),
        test_coverage_findings=_deserialize_optional(
            state.get("test_coverage_findings"),
            TestCoverageFindings,
        ),
    )


def build_initial_state(
    *,
    diff_context: DiffContext,
    config: SentinelConfig,
    interactive: bool,
    engine: str,
) -> CommitSentinelState:
    return CommitSentinelState(
        diff_text=diff_context.raw_diff,
        diff_context=diff_context.model_dump(mode="json"),
        project_root=str(diff_context.project_root),
        config=config.model_dump(mode="json"),
        interactive=interactive,
        engine=engine,
        logic_findings=None,
        hallucination_findings=None,
        security_findings=None,
        consistency_findings=None,
        test_coverage_findings=None,
        evidence_bundle=serialize_model(EvidenceBundle()),
        escalation_decision=None,
        deep_dive_findings=None,
        human_overrides=[],
        verdict=None,
    )


def _deserialize_optional(
    payload: SerializedModel | None,
    schema: type[BaseModel],
) -> BaseModel | None:
    if payload is None:
        return None
    return schema.model_validate(payload)
