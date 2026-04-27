from __future__ import annotations

from pathlib import Path

import commitsentinel.tools.pylint_tools as pylint_tools
from commitsentinel.tools import (
    check_attribute_access,
    check_imports,
    execute_pylint,
    is_support_glue_file,
    is_test_file,
    run_ast_analysis,
    run_semgrep,
    scan_for_secrets,
    validate_function_signatures,
)
from commitsentinel.errors import LiveLLMRequiredError
from commitsentinel.graph.agents.base import invoke_structured_model
from commitsentinel.models.findings import LogicFindings
from commitsentinel.subprocess_utils import CommandResult


def test_scan_for_secrets_only_flags_added_lines() -> None:
    diff_text = "\n".join(
        [
            "--- a/app.py",
            "+++ b/app.py",
            '-api_key = "should_not_match_12345"',
            '+api_key = "real_secret_12345"',
            '+token = "anothersecret67890"',
            " secret = 'not-a-diff-line'",
        ]
    )

    report = scan_for_secrets(diff_text)

    assert [match.secret_type for match in report.matches] == ["api_key", "api_key"]
    assert all(match.line in {4, 5} for match in report.matches)


def test_static_analysis_wrappers_report_import_signature_and_attribute_problems() -> None:
    code = "\n".join(
        [
            "import math",
            "import definitely_missing_package",
            "",
            "def demo(value):",
            "    return math.sqrt(value, 2) + math.not_real()",
        ]
    )

    import_report = check_imports(code, project_root=".")
    signature_report = validate_function_signatures(code, project_root=".")
    attribute_report = check_attribute_access(code, project_root=".")

    assert [issue.module for issue in import_report.missing_modules] == ["definitely_missing_package"]
    assert [problem.symbol for problem in signature_report.problems] == ["math.sqrt"]
    assert [problem.symbol for problem in attribute_report.problems] == ["math.not_real"]


def test_import_checker_resolves_same_directory_modules(tmp_path) -> None:
    module_path = tmp_path / "utils.py"
    module_path.write_text("def slugify(value: str) -> str:\n    return value.strip().lower()\n")
    file_path = tmp_path / "test_utils.py"
    code = "from utils import slugify\n\n\ndef test_slugify():\n    assert slugify('A') == 'a'\n"

    report = check_imports(code, project_root=tmp_path, file_path=file_path)

    assert report.missing_modules == []


def test_invoke_structured_model_raises_when_live_llm_is_required() -> None:
    try:
        invoke_structured_model(
            None,
            "prompt",
            LogicFindings,
            require_success=True,
            failure_context="required test call",
        )
    except LiveLLMRequiredError as exc:
        assert "required test call" in str(exc)
    else:
        raise AssertionError("Expected LiveLLMRequiredError when live LLM mode is required.")


def test_run_ast_analysis_counts_branches_handlers_and_returns() -> None:
    code = "\n".join(
        [
            "def demo(value):",
            "    try:",
            "        if value > 1:",
            "            return value",
            "    except ValueError:",
            "        return 0",
        ]
    )

    report = run_ast_analysis(code)

    assert report.functions == ["demo"]
    assert report.branch_count == 2
    assert report.exception_handlers == 1
    assert report.returns == 2


def test_execute_pylint_uses_valid_json_for_combined_exit_code(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "pricing.py"
    target.write_text("percent = eval(percent)\n")

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: executable == "pylint")
    monkeypatch.setattr(
        pylint_tools,
        "run_command",
        lambda *args, **kwargs: CommandResult(
            command=["pylint"],
            returncode=20,
            stdout=(
                '[{"path": "pricing.py", "line": 1, "symbol": "eval-used", '
                '"message-id": "W0123", "message": "Use of eval", "type": "warning"}]'
            ),
            stderr="",
        ),
    )

    report = execute_pylint(target)

    assert report.skipped is False
    assert report.messages[0].symbol == "eval-used"
    assert report.warnings == ["pylint returned findings with exit code 20."]
    assert report.analysis_notes == []


def test_execute_pylint_reports_non_json_output(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "pricing.py"
    target.write_text("percent = eval(percent)\n")

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: executable == "pylint")
    monkeypatch.setattr(
        pylint_tools,
        "run_command",
        lambda *args, **kwargs: CommandResult(
            command=["pylint"],
            returncode=32,
            stdout="fatal: nope",
            stderr="fatal: nope",
        ),
    )

    report = execute_pylint(target)

    assert report.skipped is True
    assert report.messages == []
    assert report.warnings == ["pylint returned non-JSON output; skipping lint findings."]


def test_execute_pylint_reports_missing_binary(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "pricing.py"
    target.write_text("percent = eval(percent)\n")

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: False)

    report = execute_pylint(target)

    assert report.skipped is True
    assert report.warnings == [
        "pylint not found in PATH or alongside the active CommitSentinel interpreter; skipping logic lint checks."
    ]


def test_execute_pylint_downgrades_low_signal_test_noise(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "tests" / "test_service.py"
    target.parent.mkdir()
    target.write_text("def test_service(sample_fixture):\n    assert sample_fixture is not None\n")

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: executable == "pylint")
    monkeypatch.setattr(
        pylint_tools,
        "run_command",
        lambda *args, **kwargs: CommandResult(
            command=["pylint"],
            returncode=16,
            stdout=(
                '[{"path": "tests/test_service.py", "line": 1, "symbol": "missing-module-docstring", '
                '"message-id": "C0114", "message": "Missing module docstring", "type": "convention"}, '
                '{"path": "tests/test_service.py", "line": 1, "symbol": "redefined-outer-name", '
                '"message-id": "W0621", "message": "Redefining name from outer scope", "type": "warning"}]'
            ),
            stderr="",
        ),
    )

    report = execute_pylint(target)

    assert report.messages == []
    assert report.warnings == []
    assert any("test-only docstring/fixture style noise" in note for note in report.analysis_notes)


def test_execute_pylint_downgrades_framework_dynamic_false_positive(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "models.py"
    target.write_text(
        "\n".join(
            [
                "from pydantic import BaseModel",
                "",
                "class Payload(BaseModel):",
                "    count: int",
                "",
                "def as_dict(payload: Payload):",
                "    return payload.model_dump()",
            ]
        )
    )

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: executable == "pylint")
    monkeypatch.setattr(
        pylint_tools,
        "run_command",
        lambda *args, **kwargs: CommandResult(
            command=["pylint"],
            returncode=2,
            stdout=(
                '[{"path": "models.py", "line": 7, "symbol": "no-member", '
                '"message-id": "E1101", "message": "Instance of Payload has no model_dump member", "type": "error"}]'
            ),
            stderr="",
        ),
    )

    report = execute_pylint(target)

    assert report.messages == []
    assert report.warnings == []
    assert any("pytest/Pydantic-style dynamic behavior" in note for note in report.analysis_notes)


def test_execute_pylint_downgrades_fieldinfo_no_member_false_positive(monkeypatch, tmp_path: Path) -> None:
    target = tmp_path / "parser.py"
    target.write_text("current_file.additions.append(raw_line[1:])\n")

    monkeypatch.setattr(pylint_tools, "command_exists", lambda executable: executable == "pylint")
    monkeypatch.setattr(
        pylint_tools,
        "run_command",
        lambda *args, **kwargs: CommandResult(
            command=["pylint"],
            returncode=2,
            stdout=(
                '[{"path": "parser.py", "line": 1, "symbol": "no-member", '
                '"message-id": "E1101", "message": "Instance of \'FieldInfo\' has no \'append\' member", "type": "error"}]'
            ),
            stderr="",
        ),
    )

    report = execute_pylint(target)

    assert report.messages == []
    assert report.warnings == []
    assert any("pytest/Pydantic-style dynamic behavior" in note for note in report.analysis_notes)


def test_execute_pylint_skips_deleted_files_without_missing_file_warning(tmp_path: Path) -> None:
    report = execute_pylint(tmp_path / "deleted.py", deleted=True)

    assert report.skipped is True
    assert report.skip_reason == "deleted_file"
    assert report.warnings == []
    assert report.analysis_notes == []


def test_run_semgrep_skips_deleted_files_without_missing_file_warning(tmp_path: Path) -> None:
    report = run_semgrep(tmp_path / "deleted.py", deleted=True)

    assert report.skipped is True
    assert report.skip_reason == "deleted_file"
    assert report.warnings == []


def test_path_role_helpers_handle_posix_and_windows_style_paths() -> None:
    assert is_test_file("tests/test_service.py") is True
    assert is_test_file(r"pkg\\tests\\conftest.py") is True
    assert is_support_glue_file("pkg/compat/adapter.py") is True
    assert is_support_glue_file(r"pkg\\wrappers\\shim.py") is True
    assert is_support_glue_file("pkg/module.py") is False
