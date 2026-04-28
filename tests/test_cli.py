from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from commitsentinel.cli import app
from commitsentinel.constants import (
    DEEPSEEK_ENV_API_KEY,
    DEEPSEEK_ENV_BASE_URL,
    DEEPSEEK_ENV_MODEL,
    REVIEW_MODE_TOOL_ONLY_DEBUG,
)
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.errors import EngineUnavailableError
from commitsentinel.graph.checkpoints import LangGraphRunStore
from commitsentinel.graph.graph import LangGraphReviewEngine
from commitsentinel.graph.nodes.human_loop import HumanInterruptPayload
from commitsentinel.graph.state import build_initial_state
from commitsentinel.models.findings import AllFindings
from commitsentinel.models.verdict import VerdictReport
from commitsentinel.config import DEFAULT_CONFIG

runner = CliRunner()


def test_review_without_llm_fails_by_default(monkeypatch, tmp_path: Path) -> None:
    patch_path = _write_patch_fixture(tmp_path)

    def fail_build_llm(_config):
        raise EngineUnavailableError("missing live client")

    monkeypatch.setattr("commitsentinel.cli.resolve_config_path", lambda config_path, cwd: None)
    monkeypatch.setattr("commitsentinel.cli.build_llm", fail_build_llm)

    result = runner.invoke(
        app,
        ["review", "--diff", str(patch_path), "--no-interactive"],
    )

    assert result.exit_code == 2
    assert "Live LLM review required" in result.stdout
    assert "failure_stage=client_build" in result.stdout


def test_review_ignores_legacy_require_live_llm_false_for_formal_review(
    monkeypatch, tmp_path: Path
) -> None:
    patch_path = _write_patch_fixture(tmp_path)
    config_path = tmp_path / "commitsentinel.yaml"
    config_path.write_text("review:\n  require_live_llm: false\n  allow_tool_only_debug: false\n")
    captured = {}

    def fail_build_llm(config):
        captured["require_live_llm"] = config.review.require_live_llm
        captured["allow_tool_only_debug"] = config.review.allow_tool_only_debug
        raise EngineUnavailableError("missing live client")

    monkeypatch.setattr("commitsentinel.cli.build_llm", fail_build_llm)

    result = runner.invoke(
        app,
        [
            "review",
            "--diff",
            str(patch_path),
            "--config",
            str(config_path),
            "--no-interactive",
        ],
    )

    assert result.exit_code == 2
    assert captured["require_live_llm"] is True
    assert captured["allow_tool_only_debug"] is False
    assert "Live LLM review required" in result.stdout


def test_apply_cli_overrides_keeps_formal_review_default() -> None:
    config = DEFAULT_CONFIG.model_copy(
        update={"review": DEFAULT_CONFIG.review.model_copy(update={"require_live_llm": False})}
    )

    from commitsentinel.cli import _apply_cli_overrides

    resolved = _apply_cli_overrides(
        config,
        output_format=None,
        output_file=None,
        max_diff_lines=None,
    )

    assert resolved.review.require_live_llm is True
    assert resolved.review.allow_tool_only_debug is False


def test_apply_cli_overrides_tool_only_debug_is_explicit() -> None:
    from commitsentinel.cli import _apply_cli_overrides

    resolved = _apply_cli_overrides(
        DEFAULT_CONFIG,
        output_format=None,
        output_file=None,
        max_diff_lines=None,
        allow_tool_only_debug=True,
    )

    assert resolved.review.require_live_llm is False
    assert resolved.review.allow_tool_only_debug is True


def test_review_tool_only_debug_runs_without_llm_and_marks_report(monkeypatch, tmp_path: Path) -> None:
    patch_path = _write_patch_fixture(tmp_path)
    captured = {}

    def fail_build_llm(_config):
        raise AssertionError("tool-only debug must not build an LLM client")

    class FakeEngine:
        def run_review(self, *, diff_context, config, interactive, console=None):
            captured["config"] = config
            captured["interactive"] = interactive
            return VerdictReport(
                overall_score=0.0,
                severity_label="CLEAN",
                priority_findings=[],
                full_findings=AllFindings(),
                recommended_actions=["ok"],
                review_passed=True,
                tooling_warnings=[],
                analysis_notes=[],
                human_context=[],
                engine="langgraph",
            )

    def resolve_engine(_engine, llm):
        captured["llm"] = llm
        return FakeEngine()

    monkeypatch.setattr("commitsentinel.cli.build_llm", fail_build_llm)
    monkeypatch.setattr("commitsentinel.cli._resolve_engine", resolve_engine)

    result = runner.invoke(
        app,
        [
            "review",
            "--diff",
            str(patch_path),
            "--no-interactive",
            "--tool-only-debug",
            "--output-format",
            "json",
        ],
    )

    assert result.exit_code == 0
    assert captured["llm"] is None
    assert captured["interactive"] is False
    assert captured["config"].review.require_live_llm is False
    assert captured["config"].review.allow_tool_only_debug is True
    assert f'"review_mode": "{REVIEW_MODE_TOOL_ONLY_DEBUG}"' in result.stdout
    assert "TOOL-ONLY DEBUG MODE" in result.stdout
    assert "not a complete review" in result.stdout


def test_deepseek_review_uses_env_profile_and_runs(monkeypatch, tmp_path: Path) -> None:
    patch_path = _write_patch_fixture(tmp_path)
    config_path = tmp_path / "commitsentinel.yaml"
    config_path.write_text("review:\n  require_live_llm: false\n  allow_tool_only_debug: true\n")
    captured = {}

    monkeypatch.setenv(DEEPSEEK_ENV_API_KEY, "deepseek-key")
    monkeypatch.setenv(DEEPSEEK_ENV_BASE_URL, "https://api.deepseek.com")
    monkeypatch.setenv(DEEPSEEK_ENV_MODEL, "deepseek-v4-flash")

    class FakeEngine:
        def run_review(self, *, diff_context, config, interactive, console=None):
            captured["config"] = config
            captured["interactive"] = interactive
            return VerdictReport(
                overall_score=0.0,
                severity_label="CLEAN",
                priority_findings=[],
                full_findings=AllFindings(),
                recommended_actions=["ok"],
                review_passed=True,
                tooling_warnings=[],
                analysis_notes=[],
                human_context=[],
                engine="langgraph",
            )

    monkeypatch.setattr("commitsentinel.cli.build_llm", lambda config: object())
    monkeypatch.setattr("commitsentinel.cli._resolve_engine", lambda engine, llm: FakeEngine())

    result = runner.invoke(
        app,
        [
            "deepseek-review",
            "--diff",
            str(patch_path),
            "--config",
            str(config_path),
            "--no-interactive",
            "--max-diff-lines",
            "321",
        ],
    )

    assert result.exit_code == 0
    assert captured["interactive"] is False
    assert captured["config"].review.require_live_llm is True
    assert captured["config"].review.allow_tool_only_debug is False
    assert captured["config"].review.max_diff_lines == 321
    assert captured["config"].llm.api_key == "deepseek-key"
    assert captured["config"].llm.base_url == "https://api.deepseek.com"
    assert captured["config"].llm.model == "deepseek-v4-flash"


def test_review_uses_explicit_project_root_for_patch_context(monkeypatch, tmp_path: Path) -> None:
    repo_root = tmp_path / "target-repo"
    repo_root.mkdir()
    (repo_root / "sample.py").write_text("value = 1\n")
    patch_path = tmp_path / "changes.patch"
    patch_path.write_text(
        "\n".join(
            [
                "diff --git a/sample.py b/sample.py",
                "--- a/sample.py",
                "+++ b/sample.py",
                "@@ -0,0 +1,1 @@",
                "+value = 1",
            ]
        )
    )
    captured = {}

    class FakeEngine:
        def run_review(self, *, diff_context, config, interactive, console=None):
            captured["project_root"] = diff_context.project_root
            captured["full_new_content"] = diff_context.changed_files[0].full_new_content
            return VerdictReport(
                overall_score=0.0,
                severity_label="CLEAN",
                priority_findings=[],
                full_findings=AllFindings(),
                recommended_actions=["ok"],
                review_passed=True,
                tooling_warnings=[],
                analysis_notes=[],
                human_context=[],
                engine="langgraph",
            )

    monkeypatch.setattr("commitsentinel.cli.build_llm", lambda config: object())
    monkeypatch.setattr("commitsentinel.cli._resolve_engine", lambda engine, llm: FakeEngine())

    result = runner.invoke(
        app,
        [
            "review",
            "--diff",
            str(patch_path),
            "--project-root",
            str(repo_root),
            "--no-interactive",
        ],
    )

    assert result.exit_code == 0
    assert captured["project_root"] == repo_root.resolve()
    assert captured["full_new_content"] == "value = 1\n"


def test_review_max_diff_lines_cli_override_wins_over_config(monkeypatch, tmp_path: Path) -> None:
    patch_path = _write_patch_fixture(tmp_path)
    config_path = tmp_path / "commitsentinel.yaml"
    config_path.write_text("review:\n  max_diff_lines: 1\n")
    captured = {}

    class FakeEngine:
        def run_review(self, *, diff_context, config, interactive, console=None):
            captured["max_diff_lines"] = config.review.max_diff_lines
            captured["total_diff_lines"] = diff_context.total_diff_lines
            captured["review_diff_lines"] = diff_context.review_diff_lines
            return VerdictReport(
                overall_score=0.0,
                severity_label="CLEAN",
                priority_findings=[],
                full_findings=AllFindings(),
                recommended_actions=["ok"],
                review_passed=True,
                tooling_warnings=[],
                analysis_notes=[],
                human_context=[],
                engine="langgraph",
            )

    monkeypatch.setattr("commitsentinel.cli.build_llm", lambda config: object())
    monkeypatch.setattr("commitsentinel.cli._resolve_engine", lambda engine, llm: FakeEngine())

    result = runner.invoke(
        app,
        [
            "review",
            "--diff",
            str(patch_path),
            "--config",
            str(config_path),
            "--max-diff-lines",
            "5",
            "--no-interactive",
        ],
    )

    assert result.exit_code == 0
    assert captured["max_diff_lines"] == 5
    assert captured["total_diff_lines"] == 5
    assert captured["review_diff_lines"] == 5


def test_review_rejects_crewai_engine(tmp_path: Path) -> None:
    patch_path = _write_patch_fixture(tmp_path)

    result = runner.invoke(
        app,
        ["review", "--diff", str(patch_path), "--engine", "crewai", "--no-interactive"],
    )

    assert result.exit_code == 2
    assert "Engine `crewai` is no longer supported" in result.stdout


def test_resume_command_auto_continues_persisted_langgraph_run(tmp_path: Path) -> None:
    run_id = _create_interrupted_langgraph_run(tmp_path)

    result = runner.invoke(
        app,
        [
            "resume",
            run_id,
            "--project-root",
            str(tmp_path),
            "--no-interactive",
        ],
    )

    assert result.exit_code == 1
    assert f"Resumed LangGraph run id: {run_id}" in result.stdout


def _write_patch_fixture(tmp_path: Path) -> Path:
    target = tmp_path / "sample.py"
    target.write_text("value = 1\n")
    patch_path = tmp_path / "changes.patch"
    patch_path.write_text(
        "\n".join(
            [
                "diff --git a/sample.py b/sample.py",
                "--- a/sample.py",
                "+++ b/sample.py",
                "@@ -0,0 +1,1 @@",
                "+value = 1",
            ]
        )
    )
    return patch_path


def _create_interrupted_langgraph_run(tmp_path: Path) -> str:
    file_path = tmp_path / "sample.py"
    file_path.write_text(
        "\n".join(
            [
                "import math",
                "",
                "def demo(value):",
                '    print("debug")',
                "    return math.not_real(value)",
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
            "+",
            "+def demo(value):",
            '+    print("debug")',
            "+    return math.not_real(value)",
        ]
    )
    diff_context = parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            ),
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )
    run_id = "cli-resume-run"
    run_store = LangGraphRunStore(tmp_path)
    run_store.create_run(run_id=run_id, interactive=True)
    engine = LangGraphReviewEngine(llm=None)
    compiled = engine._build_graph(checkpointer=run_store.build_checkpointer(run_id))
    state = build_initial_state(
        diff_context=diff_context,
        config=config,
        interactive=True,
        engine=engine.name,
    )
    result = compiled.invoke(state, config={"configurable": {"thread_id": run_id}})
    payload = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))
    run_store.update_run(
        run_id,
        status="interrupted",
        interactive=True,
        latest_interrupt=payload.model_dump(mode="json"),
        last_error=None,
    )
    return run_id
