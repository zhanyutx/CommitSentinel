from __future__ import annotations

from pathlib import Path

import commitsentinel.graph.agents.logic_auditor as logic_auditor
from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.graph.contracts import ReviewInputs
from commitsentinel.graph.agents.hallucination_hunter import run_hallucination_hunter
from commitsentinel.graph.agents.logic_auditor import run_logic_auditor
from commitsentinel.graph.agents.security_scanner import run_security_scanner
from commitsentinel.graph.agents.test_coverage_assessor import run_test_coverage_assessor
from commitsentinel.tools.pylint_tools import LintReport


def _tool_only_config():
    return DEFAULT_CONFIG.model_copy(
        update={
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )


def test_hallucination_hunter_uses_tool_evidence_without_llm(tmp_path: Path) -> None:
    file_path = tmp_path / "sample.py"
    file_path.write_text(
        "\n".join(
            [
                "import math",
                "import definitely_missing_package",
                "",
                "def demo(value):",
                "    return math.sqrt(value, 2) + math.not_real()",
                "",
            ]
        )
    )
    raw_diff = "\n".join(
        [
            "diff --git a/sample.py b/sample.py",
            "--- a/sample.py",
            "+++ b/sample.py",
            "@@ -0,0 +1,5 @@",
            "+import math",
            "+import definitely_missing_package",
            "+",
            "+def demo(value):",
            "+    return math.sqrt(value, 2) + math.not_real()",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    findings = run_hallucination_hunter(
        ReviewInputs(diff_context=diff_context, config=_tool_only_config(), llm=None)
    )

    assert [issue.category for issue in findings.suspicious_patterns] == ["missing_import"]
    assert findings.suspicious_patterns[0].description.startswith("Import `definitely_missing_package`")
    assert {item.symbol for item in findings.hallucinated_apis} == {"math.sqrt", "math.not_real"}
    assert "Flagged imports and API usage" in findings.summary


def test_security_scanner_flags_f_string_sql_injection_without_llm(tmp_path: Path) -> None:
    file_path = tmp_path / "db.py"
    file_path.write_text(
        "\n".join(
            [
                "import sqlite3",
                "",
                "def lookup_user(conn: sqlite3.Connection, username: str):",
                '    query = f\'SELECT id, username FROM users WHERE username = "{username}"\'',
                "    return conn.execute(query).fetchall()",
                "",
            ]
        )
    )
    raw_diff = "\n".join(
        [
            "diff --git a/db.py b/db.py",
            "--- a/db.py",
            "+++ b/db.py",
            "@@ -0,0 +1,5 @@",
            "+import sqlite3",
            "+",
            "+def lookup_user(conn: sqlite3.Connection, username: str):",
            '+    query = f\'SELECT id, username FROM users WHERE username = "{username}"\'',
            "+    return conn.execute(query).fetchall()",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    findings = run_security_scanner(
        ReviewInputs(diff_context=diff_context, config=_tool_only_config(), llm=None)
    )

    assert any(vulnerability.title == "possible_sql_injection" for vulnerability in findings.vulnerabilities)
    assert findings.summary.startswith("Security review found")


def test_logic_auditor_routes_downgraded_pylint_noise_to_notes(monkeypatch, tmp_path: Path) -> None:
    file_path = tmp_path / "tests" / "test_models.py"
    file_path.parent.mkdir()
    file_path.write_text("def test_model(payload):\n    assert payload.model_dump() == {}\n")
    raw_diff = "\n".join(
        [
            "diff --git a/tests/test_models.py b/tests/test_models.py",
            "--- a/tests/test_models.py",
            "+++ b/tests/test_models.py",
            "@@ -0,0 +1,2 @@",
            "+def test_model(payload):",
            "+    assert payload.model_dump() == {}",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    monkeypatch.setattr(
        logic_auditor,
        "execute_pylint",
        lambda *args, **kwargs: LintReport(
            messages=[],
            analysis_notes=[
                "Moved 2 low-signal pylint findings in tests/test_models.py to analysis notes because test-only docstring/fixture style noise should not crowd logic review (missing-module-docstring, redefined-outer-name)."
            ],
        ),
    )

    findings = run_logic_auditor(
        ReviewInputs(diff_context=diff_context, config=_tool_only_config(), llm=None)
    )

    assert findings.issues == []
    assert any("test-only docstring/fixture style noise" in note for note in findings.warnings)


def test_test_coverage_assessor_skips_thin_compat_error_wrappers(tmp_path: Path) -> None:
    compat_dir = tmp_path / "pkg" / "compat"
    compat_dir.mkdir(parents=True)
    file_path = compat_dir / "adapter.py"
    file_path.write_text(
        "\n".join(
            [
                "def adapt_error(exc):",
                "    try:",
                "        raise RuntimeError('bad') from exc",
                "    except ValueError as err:",
                "        raise RuntimeError('bad') from err",
            ]
        )
    )
    raw_diff = "\n".join(
        [
            "diff --git a/pkg/compat/adapter.py b/pkg/compat/adapter.py",
            "--- a/pkg/compat/adapter.py",
            "+++ b/pkg/compat/adapter.py",
            "@@ -0,0 +1,5 @@",
            "+def adapt_error(exc):",
            "+    try:",
            "+        raise RuntimeError('bad') from exc",
            "+    except ValueError as err:",
            "+        raise RuntimeError('bad') from err",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    findings = run_test_coverage_assessor(
        ReviewInputs(diff_context=diff_context, config=_tool_only_config(), llm=None)
    )

    assert findings.missing_edge_case_tests == []


def test_test_coverage_assessor_flags_public_error_path_without_tests(tmp_path: Path) -> None:
    file_path = tmp_path / "service.py"
    file_path.write_text(
        "\n".join(
            [
                "def validate_order(total: int) -> int:",
                "    if total < 0:",
                "        raise ValueError('total must be non-negative')",
                "    return total",
            ]
        )
    )
    raw_diff = "\n".join(
        [
            "diff --git a/service.py b/service.py",
            "--- a/service.py",
            "+++ b/service.py",
            "@@ -0,0 +1,4 @@",
            "+def validate_order(total: int) -> int:",
            "+    if total < 0:",
            "+        raise ValueError('total must be non-negative')",
            "+    return total",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )

    findings = run_test_coverage_assessor(
        ReviewInputs(diff_context=diff_context, config=_tool_only_config(), llm=None)
    )

    assert len(findings.missing_edge_case_tests) == 1
    assert findings.missing_edge_case_tests[0].description.startswith(
        "Changed public error-path behavior in `validate_order`"
    )
    assert "raise ValueError('total must be non-negative')" in findings.missing_edge_case_tests[0].evidence
