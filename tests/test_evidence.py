from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

import commitsentinel.graph.graph as graph_module
import commitsentinel.tools.evidence_collectors as evidence_collectors
from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.diff.models import ChangedFile, DiffContext
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.nodes.evidence import build_evidence_bundle
from commitsentinel.graph.specialists import SpecialistDefinition
from commitsentinel.graph.state import (
    build_initial_state,
    deserialize_config,
    deserialize_diff_context,
    deserialize_evidence_bundle,
    serialize_model,
)
from commitsentinel.models.evidence import (
    BehaviorChange,
    CallsiteImpact,
    EvidenceBundle,
    SymbolChange,
    TestSignal as EvidenceTestSignal,
    ToolEvidence,
)
from commitsentinel.models.findings import LogicFindings
from commitsentinel.tools.bandit_tools import BanditIssue, BanditReport
from commitsentinel.tools.ruff_tools import RuffMessage, RuffReport
from commitsentinel.tools.semgrep_tools import SemgrepReport


def _config_without_external_collectors():
    return DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={
                    "pylint_enabled": False,
                    "ruff_enabled": False,
                    "bandit_enabled": False,
                    "coverage_run_enabled": False,
                }
            ),
        }
    )


def test_evidence_bundle_model_dump_round_trips() -> None:
    bundle = EvidenceBundle(
        changed_files=["commitsentinel/review.py"],
        tool_evidence=[
            ToolEvidence(
                source="ruff",
                category="lint",
                file="commitsentinel/review.py",
                line=12,
                symbol="run_review",
                severity="low",
                confidence="high",
                message="Unused import.",
                evidence=["F401"],
                raw_code="from typing import Any",
                url="https://docs.astral.sh/ruff/rules/unused-import/",
            )
        ],
        symbol_changes=[
            SymbolChange(
                file="commitsentinel/review.py",
                symbol="run_review",
                kind="function",
                change_type="signature",
                line=10,
                signature_before="run_review(diff)",
                signature_after="run_review(diff, evidence)",
                notes=["Added evidence parameter."],
            )
        ],
        behavior_changes=[
            BehaviorChange(
                file="commitsentinel/review.py",
                symbol="run_review",
                line=20,
                change_type="return_contract",
                before="Returned findings only.",
                after="Returns findings with evidence.",
                risk="Callers expecting the older shape may fail.",
                confidence="medium",
            )
        ],
        callsite_impacts=[
            CallsiteImpact(
                changed_symbol="run_review",
                caller_file="commitsentinel/cli.py",
                caller_line=50,
                usage="run_review(diff)",
                risk="Caller must pass or tolerate evidence.",
                confidence="low",
            )
        ],
        test_signals=[
            EvidenceTestSignal(
                symbol="run_review",
                file="tests/test_review.py",
                existing_tests=["test_review_smoke"],
                missing_scenarios=["evidence serialization"],
                weak_assertions=["asserts only non-empty result"],
            )
        ],
        warnings=["pylint was not installed"],
    )

    payload = bundle.model_dump(mode="json")
    assert EvidenceBundle.model_validate(payload) == bundle


def test_state_serializes_and_deserializes_evidence_bundle(tmp_path: Path) -> None:
    diff_context = DiffContext(
        changed_files=[ChangedFile(path="commitsentinel/review.py", language="python")],
        raw_diff="diff --git a/commitsentinel/review.py b/commitsentinel/review.py",
        project_root=tmp_path,
        source="patch",
    )
    state = build_initial_state(
        diff_context=diff_context,
        config=DEFAULT_CONFIG,
        interactive=False,
        engine="langgraph",
    )

    assert deserialize_evidence_bundle(state.get("evidence_bundle")) == EvidenceBundle()

    expected_bundle = EvidenceBundle(
        changed_files=["commitsentinel/review.py"],
        tool_evidence=[
            ToolEvidence(
                source="semgrep",
                category="security",
                file="commitsentinel/review.py",
                line=7,
                severity="medium",
                message="Potentially unsafe call.",
            )
        ],
    )
    state["evidence_bundle"] = serialize_model(expected_bundle)

    restored_state = json.loads(json.dumps(state))
    restored_diff_context = deserialize_diff_context(restored_state["diff_context"])
    restored_config = deserialize_config(restored_state["config"])
    restored_bundle = deserialize_evidence_bundle(restored_state["evidence_bundle"])

    assert restored_diff_context.project_root == tmp_path
    assert restored_config == DEFAULT_CONFIG
    assert restored_bundle == expected_bundle


def test_build_evidence_bundle_includes_changed_files_and_diff_warnings(tmp_path: Path) -> None:
    diff_context = DiffContext(
        changed_files=[
            ChangedFile(path="commitsentinel/review.py", language="python"),
            ChangedFile(path="README.md", language="markdown"),
        ],
        raw_diff="diff --git a/commitsentinel/review.py b/commitsentinel/review.py",
        project_root=tmp_path,
        source="patch",
        warnings=["Diff was truncated for prompt review."],
    )

    bundle = build_evidence_bundle(diff_context, DEFAULT_CONFIG)

    assert bundle.changed_files == ["commitsentinel/review.py", "README.md"]
    assert bundle.warnings == ["Diff was truncated for prompt review."]
    assert bundle.tool_evidence == []


def test_build_evidence_bundle_collects_security_evidence_from_sql_injection_fixture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    raw_diff = (repo_root / "tests/fixtures/sample_diffs/sql_injection.patch").read_text()
    diff_context = parse_diff_text(
        raw_diff,
        project_root=repo_root,
        source="patch",
        max_diff_lines=100,
    )
    monkeypatch.setattr(evidence_collectors, "run_semgrep", lambda *args, **kwargs: SemgrepReport())

    bundle = build_evidence_bundle(diff_context, _config_without_external_collectors())

    assert all(
        item.source and item.category and item.severity and item.message
        for item in bundle.tool_evidence
    )
    assert any(
        item.source == "security_static"
        and item.category == "security"
        and item.symbol == "possible_sql_injection"
        and item.severity == "critical"
        for item in bundle.tool_evidence
    )


def test_build_evidence_bundle_collects_api_evidence_from_invented_api_fixture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    raw_diff = (repo_root / "tests/fixtures/sample_diffs/hallucinated_pandas_api.patch").read_text()
    diff_context = parse_diff_text(
        raw_diff,
        project_root=repo_root,
        source="patch",
        max_diff_lines=100,
    )
    monkeypatch.setattr(evidence_collectors, "run_semgrep", lambda *args, **kwargs: SemgrepReport())

    bundle = build_evidence_bundle(diff_context, _config_without_external_collectors())

    api_evidence = [
        item for item in bundle.tool_evidence if item.category in {"api_compat", "hallucination"}
    ]
    assert all(
        item.source and item.category and item.severity and item.message
        for item in api_evidence
    )
    assert any(
        (item.symbol and "read_excel_fast" in item.symbol)
        or "pandas" in item.message
        or item.symbol == "pandas"
        for item in api_evidence
    )


def test_build_evidence_bundle_records_collector_failures(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    diff_context = DiffContext(
        changed_files=[ChangedFile(path="commitsentinel/review.py", language="python")],
        raw_diff="diff --git a/commitsentinel/review.py b/commitsentinel/review.py",
        project_root=tmp_path,
        source="patch",
    )

    def fail_pylint(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("commitsentinel.graph.nodes.evidence.collect_pylint_evidence", fail_pylint)

    bundle = build_evidence_bundle(diff_context, _config_without_external_collectors())

    assert any("Evidence collector `pylint` failed: boom" in item for item in bundle.warnings)


def test_collect_ruff_and_bandit_disabled_switches_skip_tools(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    diff_context = DiffContext(
        changed_files=[
            ChangedFile(
                path="sample.py",
                language="python",
                additions=["import os"],
                added_line_numbers=[1],
                full_new_content="import os\n",
            )
        ],
        raw_diff="diff --git a/sample.py b/sample.py",
        project_root=tmp_path,
        source="patch",
    )
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"ruff_enabled": False, "bandit_enabled": False}
            )
        }
    )
    monkeypatch.setattr(
        evidence_collectors,
        "run_ruff",
        lambda *args, **kwargs: pytest.fail("run_ruff should not be called"),
    )
    monkeypatch.setattr(
        evidence_collectors,
        "run_bandit",
        lambda *args, **kwargs: pytest.fail("run_bandit should not be called"),
    )

    ruff_result = evidence_collectors.collect_ruff_evidence(diff_context, config)
    bandit_result = evidence_collectors.collect_bandit_evidence(diff_context, config)

    assert ruff_result.tool_evidence == []
    assert ruff_result.warnings == []
    assert bandit_result.tool_evidence == []
    assert bandit_result.warnings == []


def test_collect_ruff_and_bandit_evidence_normalizes_tool_reports(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    diff_context = DiffContext(
        changed_files=[
            ChangedFile(
                path="sample.py",
                language="python",
                additions=["import os", "password = 'secret'"],
                added_line_numbers=[1, 2],
                full_new_content="import os\npassword = 'secret'\n",
            )
        ],
        raw_diff="diff --git a/sample.py b/sample.py",
        project_root=tmp_path,
        source="patch",
    )
    monkeypatch.setattr(
        evidence_collectors,
        "run_ruff",
        lambda *args, **kwargs: RuffReport(
            messages=[
                RuffMessage(
                    path="sample.py",
                    line=1,
                    code="F401",
                    message="`os` imported but unused",
                    url="https://docs.astral.sh/ruff/rules/unused-import/",
                )
            ]
        ),
    )
    monkeypatch.setattr(
        evidence_collectors,
        "run_bandit",
        lambda *args, **kwargs: BanditReport(
            issues=[
                BanditIssue(
                    path="sample.py",
                    line=2,
                    test_id="B105",
                    test_name="hardcoded_password_string",
                    issue_text="Possible hardcoded password",
                    severity="LOW",
                    confidence="HIGH",
                    code="2 password = 'secret'\n",
                )
            ]
        ),
    )

    ruff_result = evidence_collectors.collect_ruff_evidence(diff_context, DEFAULT_CONFIG)
    bandit_result = evidence_collectors.collect_bandit_evidence(diff_context, DEFAULT_CONFIG)

    assert ruff_result.tool_evidence == [
        ToolEvidence(
            source="ruff",
            category="lint",
            file="sample.py",
            line=1,
            symbol="F401",
            severity="low",
            confidence="high",
            message="`os` imported but unused",
            evidence=["F401", "`os` imported but unused", "import os"],
            raw_code="import os",
            url="https://docs.astral.sh/ruff/rules/unused-import/",
        )
    ]
    assert bandit_result.tool_evidence == [
        ToolEvidence(
            source="bandit",
            category="security",
            file="sample.py",
            line=2,
            symbol="B105",
            severity="low",
            confidence="high",
            message="Possible hardcoded password",
            evidence=[
                "B105",
                "hardcoded_password_string",
                "Possible hardcoded password",
                "2 password = 'secret'",
            ],
            raw_code="2 password = 'secret'",
        )
    ]


def test_build_evidence_bundle_merges_ruff_and_bandit_tool_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    diff_context = DiffContext(
        changed_files=[ChangedFile(path="sample.py", language="python")],
        raw_diff="diff --git a/sample.py b/sample.py",
        project_root=tmp_path,
        source="patch",
    )

    monkeypatch.setattr(
        "commitsentinel.graph.nodes.evidence.collect_ruff_evidence",
        lambda *args, **kwargs: evidence_collectors.EvidenceCollectionResult(
            tool_evidence=[
                ToolEvidence(source="ruff", category="lint", file="sample.py", symbol="F401")
            ]
        ),
    )
    monkeypatch.setattr(
        "commitsentinel.graph.nodes.evidence.collect_bandit_evidence",
        lambda *args, **kwargs: evidence_collectors.EvidenceCollectionResult(
            tool_evidence=[
                ToolEvidence(
                    source="bandit",
                    category="security",
                    file="sample.py",
                    symbol="B105",
                )
            ]
        ),
    )

    bundle = build_evidence_bundle(diff_context, _config_without_external_collectors())

    assert [item.source for item in bundle.tool_evidence] == ["ruff", "bandit"]


def test_graph_runs_evidence_collection_before_specialists_and_passes_bundle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    events: list[str] = []
    received_bundles: list[EvidenceBundle | None] = []
    diff_context = DiffContext(
        changed_files=[ChangedFile(path="commitsentinel/review.py", language="python")],
        raw_diff="diff --git a/commitsentinel/review.py b/commitsentinel/review.py",
        project_root=tmp_path,
        source="patch",
        warnings=["Local analyzers still received the full diff."],
    )
    config = DEFAULT_CONFIG.model_copy(
        update={
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )
    original_evidence_collection_node = graph_module.evidence_collection_node

    def tracking_evidence_collection_node(state):
        events.append("evidence_collection")
        return original_evidence_collection_node(state)

    def tracking_specialist_runner(review_inputs: ReviewInputs) -> LogicFindings:
        events.append("specialist")
        received_bundles.append(review_inputs.evidence_bundle)
        return LogicFindings(summary="ok")

    monkeypatch.setattr(graph_module, "evidence_collection_node", tracking_evidence_collection_node)
    monkeypatch.setattr(
        graph_module,
        "SPECIALIST_DEFINITIONS",
        (
            SpecialistDefinition(
                node_name="test_specialist",
                findings_key="logic_findings",
                runner=tracking_specialist_runner,
            ),
        ),
    )

    engine = graph_module.LangGraphReviewEngine(llm=None)
    final_state = engine._build_graph().invoke(
        build_initial_state(
            diff_context=diff_context,
            config=config,
            interactive=False,
            engine=engine.name,
        ),
        config={"configurable": {"thread_id": str(uuid4())}},
    )

    assert events == ["evidence_collection", "specialist"]
    assert received_bundles == [
        EvidenceBundle(
            changed_files=["commitsentinel/review.py"],
            warnings=["Local analyzers still received the full diff."],
        )
    ]
    assert final_state["evidence_bundle"]["changed_files"] == ["commitsentinel/review.py"]


def test_review_inputs_keeps_evidence_bundle_optional(tmp_path: Path) -> None:
    review_inputs = ReviewInputs(
        diff_context=DiffContext(project_root=tmp_path),
        config=DEFAULT_CONFIG,
        llm=None,
    )

    assert review_inputs.evidence_bundle is None
