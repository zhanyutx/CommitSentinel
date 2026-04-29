from __future__ import annotations

from pathlib import Path

from commitsentinel.diff.models import ChangedFile, DiffContext
from commitsentinel.graph.prompts import (
    build_consistency_prompt,
    build_hallucination_prompt,
    build_logic_prompt,
    build_security_prompt,
    build_test_coverage_prompt,
)
from commitsentinel.models.evidence import EvidenceBundle, ToolEvidence
from commitsentinel.models.findings import (
    ConsistencyFindings,
    HallucinationFindings,
    LogicFindings,
    SecurityFindings,
    TestCoverageFindings as CoverageFindings,
)
from commitsentinel.tools.context_tools import CodebaseContext, NamingReport
from commitsentinel.tools.coverage_tools import FunctionSignature, TestCoverageMap as CoverageMap


CONTRACT_SECTIONS = (
    "Role\n",
    "Scope\n",
    "Inputs\n",
    "Must check\n",
    "Must not report\n",
    "Evidence rules\n",
    "Severity rules\n",
    "Dedup rules\n",
    "Uncertainty rules\n",
    "Output schema hint\n",
)

ISSUE_SCHEMA_FIELDS = (
    '"confidence"',
    '"source"',
    '"evidence_type"',
    '"suggested_fix"',
    '"suggested_tests"',
    '"uncertainty"',
)


def _diff_context(tmp_path: Path) -> DiffContext:
    return DiffContext(
        changed_files=[
            ChangedFile(
                path="app/service.py",
                language="python",
                additions=["def calculate(value):", "    return value + 1"],
                added_line_numbers=[10, 11],
                full_new_content="def calculate(value):\n    return value + 1\n",
            )
        ],
        total_additions=2,
        total_deletions=0,
        raw_diff=(
            "diff --git a/app/service.py b/app/service.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+def calculate(value):\n"
            "+    return value + 1\n"
        ),
        review_diff=(
            "diff --git a/app/service.py b/app/service.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+def calculate(value):\n"
            "+    return value + 1\n"
        ),
        project_root=tmp_path,
        source="patch",
        total_diff_lines=4,
        review_diff_lines=4,
    )


def _evidence_bundle() -> EvidenceBundle:
    return EvidenceBundle(
        changed_files=["app/service.py"],
        tool_evidence=[
            ToolEvidence(
                source="pylint",
                category="pylint_logic",
                file="app/service.py",
                line=11,
                symbol="unused-variable",
                severity="low",
                confidence="medium",
                message="Example tool evidence.",
                evidence=["W0612", "return value + 1"],
                raw_code="return value + 1",
            )
        ],
        warnings=["local analyzer warning"],
    )


def _all_prompts(tmp_path: Path, evidence_bundle: EvidenceBundle | None) -> list[str]:
    diff_context = _diff_context(tmp_path)
    return [
        build_logic_prompt(diff_context, evidence_bundle, LogicFindings(summary="base")),
        build_hallucination_prompt(
            diff_context,
            evidence_bundle,
            HallucinationFindings(summary="base"),
        ),
        build_security_prompt(diff_context, evidence_bundle, SecurityFindings(summary="base")),
        build_consistency_prompt(
            diff_context,
            evidence_bundle,
            ConsistencyFindings(summary="base"),
            codebase_context=CodebaseContext(),
            naming_patterns=NamingReport(),
        ),
        build_test_coverage_prompt(
            diff_context,
            evidence_bundle,
            CoverageFindings(summary="base"),
            function_extraction=[
                FunctionSignature(name="calculate", file="app/service.py", line=10)
            ],
            coverage_map=CoverageMap(missing=["calculate"]),
        ),
    ]


def test_specialist_prompts_include_task_contract_and_evidence_rules(tmp_path: Path) -> None:
    for prompt in _all_prompts(tmp_path, _evidence_bundle()):
        for section in CONTRACT_SECTIONS:
            assert section in prompt
        assert "Do not duplicate preliminary findings" in prompt
        assert "Every issue must cite at least one concrete diff/tool/repo evidence item" in prompt
        assert "Put weak evidence in uncertainty/warnings" in prompt
        assert "EvidenceBundle JSON fragment (compressed" in prompt
        assert '"source": "pylint"' in prompt
        assert '"raw_code": "return value + 1"' in prompt


def test_specialist_prompts_build_with_empty_evidence_bundle(tmp_path: Path) -> None:
    for prompt in _all_prompts(tmp_path, EvidenceBundle()):
        assert "EvidenceBundle JSON fragment" in prompt
        assert "```json\n{}\n```" in prompt
        assert "Preliminary findings JSON fragment" in prompt


def test_test_coverage_prompt_requires_complete_missing_edge_case_issues(tmp_path: Path) -> None:
    prompt = build_test_coverage_prompt(
        _diff_context(tmp_path),
        EvidenceBundle(),
        CoverageFindings(summary="base"),
        function_extraction=[
            FunctionSignature(name="calculate", file="app/service.py", line=10)
        ],
        coverage_map=CoverageMap(missing=["calculate"]),
    )

    assert "Each missing_edge_case_tests element must be a complete Issue object" in prompt
    for field in ISSUE_SCHEMA_FIELDS:
        assert field in prompt
    assert "evidence, evidence_type, and suggested_tests must be JSON arrays of strings" in prompt
    assert 'agent must be "test_coverage_assessor"' in prompt
    assert '"missing_error_path_test" or "missing_test"' in prompt
    assert "Do not emit shorthand objects" in prompt


def test_issue_output_prompts_include_complete_issue_schema_fields(tmp_path: Path) -> None:
    diff_context = _diff_context(tmp_path)
    issue_prompts = [
        build_logic_prompt(diff_context, EvidenceBundle(), LogicFindings(summary="base")),
        build_hallucination_prompt(
            diff_context,
            EvidenceBundle(),
            HallucinationFindings(summary="base"),
        ),
        build_consistency_prompt(
            diff_context,
            EvidenceBundle(),
            ConsistencyFindings(summary="base"),
            codebase_context=CodebaseContext(),
            naming_patterns=NamingReport(),
        ),
        build_test_coverage_prompt(
            diff_context,
            EvidenceBundle(),
            CoverageFindings(summary="base"),
            function_extraction=[
                FunctionSignature(name="calculate", file="app/service.py", line=10)
            ],
            coverage_map=CoverageMap(missing=["calculate"]),
        ),
    ]

    for prompt in issue_prompts:
        assert "Issue object fields" in prompt
        for field in ISSUE_SCHEMA_FIELDS:
            assert field in prompt


def test_security_prompt_keeps_vulnerability_evidence_specific(tmp_path: Path) -> None:
    prompt = build_security_prompt(
        _diff_context(tmp_path),
        EvidenceBundle(),
        SecurityFindings(summary="base"),
    )

    assert "specific, concrete support in Vulnerability.evidence" in prompt


def test_prompt_text_truncation_keeps_about_600_chars(tmp_path: Path) -> None:
    retained = ("a" * 599) + "B"
    omitted = "C" + ("d" * 120)
    long_message = retained + omitted
    evidence_bundle = EvidenceBundle(
        changed_files=["app/service.py"],
        tool_evidence=[
            ToolEvidence(
                source="pylint",
                category="pylint_logic",
                file="app/service.py",
                line=11,
                symbol="too-long",
                severity="low",
                confidence="medium",
                message=long_message,
            )
        ],
    )

    prompt = build_logic_prompt(
        _diff_context(tmp_path),
        evidence_bundle,
        LogicFindings(summary="base"),
    )

    assert retained in prompt
    assert retained + "C" not in prompt
    assert "truncated 121 chars" in prompt
