"""Evidence collection node for the native LangGraph review engine."""

from __future__ import annotations

from commitsentinel.config import SentinelConfig
from commitsentinel.diff.models import DiffContext
from commitsentinel.graph.state import (
    CommitSentinelState,
    deserialize_config,
    deserialize_diff_context,
    serialize_model,
)
from commitsentinel.models.evidence import EvidenceBundle
from commitsentinel.tools.evidence_collectors import (
    EvidenceCollectionResult,
    collect_api_compat_evidence,
    collect_bandit_evidence,
    collect_pylint_evidence,
    collect_ruff_evidence,
    collect_secret_evidence,
    collect_semgrep_evidence,
    collect_test_evidence,
)


def build_evidence_bundle(diff_context: DiffContext, config: SentinelConfig) -> EvidenceBundle:
    """Build the evidence bundle shared by all specialist nodes."""
    bundle = EvidenceBundle(
        changed_files=[changed_file.path for changed_file in diff_context.changed_files],
        warnings=list(diff_context.warnings),
    )
    collectors = (
        ("pylint", lambda: collect_pylint_evidence(diff_context, config)),
        ("ruff", lambda: collect_ruff_evidence(diff_context, config)),
        ("semgrep", lambda: collect_semgrep_evidence(diff_context, config)),
        ("bandit", lambda: collect_bandit_evidence(diff_context, config)),
        ("secret_scanner", lambda: collect_secret_evidence(diff_context)),
        ("api_compat", lambda: collect_api_compat_evidence(diff_context)),
        ("test_coverage", lambda: collect_test_evidence(diff_context, config)),
    )
    for collector_name, collector in collectors:
        try:
            collector_result = collector()
        except Exception as exc:  # pragma: no cover - defensive degraded-mode guard.
            warning = f"Evidence collector `{collector_name}` failed: {exc}"
            if warning not in bundle.warnings:
                bundle.warnings.append(warning)
            continue
        _merge_collector_result(bundle, collector_result)
    return bundle


def _merge_collector_result(bundle: EvidenceBundle, result: EvidenceCollectionResult) -> None:
    bundle.tool_evidence.extend(result.tool_evidence)
    bundle.test_signals.extend(result.test_signals)
    for warning in result.warnings:
        if warning and warning not in bundle.warnings:
            bundle.warnings.append(warning)


def evidence_collection_node(state: CommitSentinelState) -> CommitSentinelState:
    diff_context = deserialize_diff_context(state["diff_context"])
    config = deserialize_config(state["config"])
    evidence_bundle = build_evidence_bundle(diff_context, config)
    return {"evidence_bundle": serialize_model(evidence_bundle)}
