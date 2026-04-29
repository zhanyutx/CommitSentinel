from __future__ import annotations

from pathlib import Path

import commitsentinel.graph.graph as graph_mod
from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.graph.agents.deep_dive import run_deep_dive
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.prompts import build_deep_dive_prompt
from commitsentinel.graph.state import serialize_model
from commitsentinel.models.deep_dive import DeepDiveFindings
from commitsentinel.models.escalation import EscalationDecision
from commitsentinel.models.evidence import CallsiteImpact, EvidenceBundle
from commitsentinel.models.findings import AllFindings, Issue, Severity
from commitsentinel.report.markdown_formatter import format_markdown


class _SchemaAwareStructuredInvoker:
    def __init__(self, llm: _SchemaAwareFakeLLM, schema: type) -> None:
        self.llm = llm
        self.schema = schema

    def invoke(self, prompt: str):
        self.llm.prompts.append(prompt)
        self.llm.schemas.append(self.schema.__name__)
        if self.schema is DeepDiveFindings:
            return self.llm.deep_dive_response
        return self.schema()


class _SchemaAwareFakeLLM:
    model = "fake-structured-reviewer"

    def __init__(self, deep_dive_response: DeepDiveFindings) -> None:
        self.deep_dive_response = deep_dive_response
        self.prompts: list[str] = []
        self.schemas: list[str] = []

    def with_structured_output(self, schema: type, method: str):
        return _SchemaAwareStructuredInvoker(self, schema)


def test_should_escalate_true_path_runs_deep_dive_and_merges_confirmed_findings(
    tmp_path: Path,
    monkeypatch,
) -> None:
    diff_context = _readme_diff_context(tmp_path)
    fake_llm = _SchemaAwareFakeLLM(_deep_dive_response())

    def fake_evidence_collection_node(state):
        _ = state
        return {
            "evidence_bundle": serialize_model(
                EvidenceBundle(
                    changed_files=["app/service.py", "app/orders.py"],
                    callsite_impacts=[
                        CallsiteImpact(
                            changed_symbol="calculate_total",
                            caller_file="app/orders.py",
                            caller_line=88,
                            usage="calculate_total(order)",
                            risk="Caller may now receive unchecked None total.",
                            confidence="high",
                        )
                    ],
                )
            )
        }

    monkeypatch.setattr(graph_mod, "evidence_collection_node", fake_evidence_collection_node)

    report = graph_mod.LangGraphReviewEngine(llm=fake_llm).run_review(
        diff_context=diff_context,
        config=DEFAULT_CONFIG,
        interactive=False,
    )

    assert "DeepDiveFindings" in fake_llm.schemas
    assert any("Stage 2 Deep-Dive Agent" in prompt for prompt in fake_llm.prompts)
    assert report.stage2_ran is True
    assert "callsite impact" in (report.stage2_reason or "")
    assert report.deep_dive_summary == "calculate_total no longer has caller-safe validation."
    assert report.deep_dive_downgraded_findings == ["style-only naming concern"]
    assert report.deep_dive_trace == ["app/service.py:calculate_total -> app/orders.py:88"]
    assert any(issue.agent == "deep_dive" for issue in report.priority_findings)
    assert any(issue.agent == "deep_dive" for issue in report.deep_dive_confirmed_findings)

    markdown = format_markdown(report)
    assert "stage2_ran=True" in markdown
    assert "deep_dive_summary=calculate_total no longer has caller-safe validation." in markdown
    assert "deep_dive_downgraded_findings=style-only naming concern" in markdown


def test_should_escalate_false_path_does_not_run_deep_dive(
    tmp_path: Path,
    monkeypatch,
) -> None:
    diff_context = _readme_diff_context(tmp_path)
    fake_llm = _SchemaAwareFakeLLM(_deep_dive_response())

    def fake_evidence_collection_node(state):
        _ = state
        return {"evidence_bundle": serialize_model(EvidenceBundle(changed_files=["README.md"]))}

    monkeypatch.setattr(graph_mod, "evidence_collection_node", fake_evidence_collection_node)

    report = graph_mod.LangGraphReviewEngine(llm=fake_llm).run_review(
        diff_context=diff_context,
        config=DEFAULT_CONFIG,
        interactive=False,
    )

    assert "DeepDiveFindings" not in fake_llm.schemas
    assert report.stage2_ran is False
    assert report.stage2_reason is None
    assert report.deep_dive_summary == ""


def test_run_deep_dive_uses_structured_llm_and_normalizes_issue_agent(tmp_path: Path) -> None:
    diff_context = _readme_diff_context(tmp_path)
    fake_llm = _SchemaAwareFakeLLM(_deep_dive_response())
    result = run_deep_dive(
        ReviewInputs(
            diff_context=diff_context,
            config=DEFAULT_CONFIG,
            llm=fake_llm,
            evidence_bundle=EvidenceBundle(changed_files=["app/orders.py"]),
        ),
        AllFindings(),
        _escalation_decision(),
    )

    assert result.confirmed_findings
    assert result.confirmed_findings[0].agent == "deep_dive"
    assert result.confirmed_findings[0].source == "hybrid"
    assert "deep_dive" in result.confirmed_findings[0].evidence_type


def test_build_deep_dive_prompt_is_bounded_and_requires_issue_fields(tmp_path: Path) -> None:
    prompt = build_deep_dive_prompt(
        _readme_diff_context(tmp_path),
        EvidenceBundle(changed_files=["app/service.py"]),
        AllFindings(),
        _escalation_decision(),
    )

    assert "Bounded scope" in prompt
    assert "Do not scan whole repo" in prompt
    assert "Focus files" in prompt
    assert "app/orders.py" in prompt
    assert "calculate_total" in prompt
    assert "Must confirm/downgrade/add only narrowly scoped findings" in prompt
    assert "Issue object fields" in prompt
    for field in (
        '"file"',
        '"line"',
        '"category"',
        '"description"',
        '"severity"',
        '"agent"',
        '"evidence"',
        '"confidence"',
        '"source"',
        '"evidence_type"',
        '"suggested_fix"',
        '"suggested_tests"',
        '"uncertainty"',
    ):
        assert field in prompt


def _deep_dive_response() -> DeepDiveFindings:
    return DeepDiveFindings(
        focus_files=["app/orders.py"],
        focus_symbols=["calculate_total"],
        root_cause_hypothesis="calculate_total no longer has caller-safe validation.",
        confirmed_findings=[
            Issue(
                file="app/orders.py",
                line=88,
                category="input_validation_regression",
                description="`calculate_total(order)` can now receive an unchecked None total.",
                severity=Severity.HIGH,
                agent="logic_auditor",
                evidence=[
                    "callsite impact: calculate_total(order)",
                    "EvidenceBundle risk: Caller may now receive unchecked None total.",
                ],
                confidence="high",
                source="hybrid",
                evidence_type=["callsite"],
                suggested_fix="Restore caller-safe validation before calculate_total is used.",
                suggested_tests=["tests/test_orders.py::test_rejects_none_total"],
            )
        ],
        downgraded_findings=["style-only naming concern"],
        cross_file_trace=["app/service.py:calculate_total -> app/orders.py:88"],
        reproduction_hints=["Call calculate_total(order) with a None total."],
        suggested_tests=["tests/test_orders.py::test_rejects_none_total"],
        suggested_fixes=["Restore caller-safe validation before calculate_total is used."],
        uncertainties=["Only the supplied callsite trace was reviewed."],
    )


def _escalation_decision() -> EscalationDecision:
    return EscalationDecision(
        should_escalate=True,
        reason="1 callsite impact requires caller-aware review.",
        focus_files=["app/orders.py"],
        focus_symbols=["calculate_total"],
        triggers=["callsite_impacts_present"],
    )


def _readme_diff_context(tmp_path: Path):
    (tmp_path / "README.md").write_text("Old title\n")
    raw_diff = "\n".join(
        [
            "diff --git a/README.md b/README.md",
            "--- a/README.md",
            "+++ b/README.md",
            "@@ -1 +1 @@",
            "-Old title",
            "+New title",
        ]
    )
    return parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )
