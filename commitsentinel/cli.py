"""Typer CLI entry point."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from commitsentinel import __version__
from commitsentinel.config import (
    DEFAULT_CONFIG_FILENAME,
    SentinelConfig,
    apply_deepseek_env_profile,
    load_config,
    resolve_config_path,
    write_default_config,
)
from commitsentinel.constants import REVIEW_MODE_TOOL_ONLY_DEBUG, TOOL_ONLY_DEBUG_WARNING
from commitsentinel.diff import build_diff_context
from commitsentinel.errors import CommitSentinelError, ConfigurationError
from commitsentinel.graph import LangGraphReviewEngine
from commitsentinel.llm import build_llm, describe_llm_config
from commitsentinel.report import render_to_console, write_report

app = typer.Typer(add_completion=False, no_args_is_help=True)
ENGINE_HELP = "Execution engine. Only `langgraph` is supported; `crewai` is retired."


def _resolve_engine(engine: str, llm: object | None):
    if engine == "langgraph":
        return LangGraphReviewEngine(llm=llm)
    if engine == "crewai":
        raise ConfigurationError(
            "Engine `crewai` is no longer supported. CommitSentinel is LangGraph-only; do not use `--engine crewai`."
        )
    raise ConfigurationError(f"Unsupported engine: {engine}")


def _apply_cli_overrides(
    config: SentinelConfig,
    *,
    output_format: str | None,
    output_file: str | None,
    max_diff_lines: int | None = None,
    require_live_llm: bool = False,
    allow_tool_only_debug: bool = False,
) -> SentinelConfig:
    resolved_allow_tool_only_debug = allow_tool_only_debug
    if require_live_llm:
        resolved_allow_tool_only_debug = False
    resolved_require_live_llm = not resolved_allow_tool_only_debug

    review = config.review.model_copy(
        update={
            "output_format": output_format or config.review.output_format,
            "output_file": output_file or config.review.output_file,
            "max_diff_lines": max_diff_lines or config.review.max_diff_lines,
            "require_live_llm": resolved_require_live_llm,
            "allow_tool_only_debug": resolved_allow_tool_only_debug,
        }
    )
    return config.model_copy(update={"review": review})


def _mark_tool_only_debug_verdict(verdict) -> None:
    verdict.review_mode = REVIEW_MODE_TOOL_ONLY_DEBUG
    if TOOL_ONLY_DEBUG_WARNING not in verdict.tooling_warnings:
        verdict.tooling_warnings.append(TOOL_ONLY_DEBUG_WARNING)


def _run_review_flow(
    *,
    console: Console,
    config: SentinelConfig,
    staged: bool,
    commit: str | None,
    diff: str | None,
    project_root: str | None,
    engine: str,
    interactive: bool,
    run_id: str | None = None,
) -> None:
    diff_context = build_diff_context(
        project_root=Path(project_root).expanduser().resolve() if project_root else Path.cwd(),
        staged=staged,
        commit=commit,
        diff_path=diff,
        max_diff_lines=config.review.max_diff_lines,
    )

    if run_id and engine != "langgraph":
        raise ConfigurationError("`--run-id` is only supported for the native LangGraph engine.")
    if engine != "langgraph":
        _resolve_engine(engine, None)

    llm = None
    if not config.review.allow_tool_only_debug:
        try:
            llm = build_llm(config)
        except Exception as exc:  # pragma: no cover - exercised in integration fallback.
            llm_diagnostics = describe_llm_config(config, failure_stage="client_build")
            raise ConfigurationError(
                f"Live LLM review required, but the client could not be built ({llm_diagnostics}): {exc}"
            ) from exc
        if llm is None:
            llm_diagnostics = describe_llm_config(config, failure_stage="client_build")
            raise ConfigurationError(
                f"Live LLM review required, but no client was produced ({llm_diagnostics})."
            )

    selected_engine = _resolve_engine(engine, llm)
    run_kwargs = {
        "diff_context": diff_context,
        "config": config,
        "interactive": interactive,
        "console": console,
    }
    if isinstance(selected_engine, LangGraphReviewEngine):
        run_kwargs["run_id"] = run_id
    verdict = selected_engine.run_review(**run_kwargs)
    if config.review.allow_tool_only_debug:
        _mark_tool_only_debug_verdict(verdict)
    if isinstance(selected_engine, LangGraphReviewEngine) and selected_engine.last_run_id:
        console.print(f"[dim]LangGraph run id: {selected_engine.last_run_id}[/dim]")

    render_to_console(verdict, config.review.output_format, console)
    if config.review.output_file:
        write_report(verdict, config.review.output_format, config.review.output_file)

    raise typer.Exit(code=0 if verdict.review_passed else 1)


@app.callback(invoke_without_command=True)
def app_callback(
    version: Annotated[
        bool,
        typer.Option("--version", help="Print the installed CommitSentinel version."),
    ] = False,
) -> None:
    if version:
        console = Console()
        console.print(__version__)
        raise typer.Exit(code=0)


def run() -> None:
    app()


@app.command()
def init(
    config_path: Annotated[
        str,
        typer.Option("--config-path", help="Destination path for the generated config file."),
    ] = DEFAULT_CONFIG_FILENAME,
) -> None:
    console = Console()
    try:
        destination = Path(config_path).expanduser().resolve()
        write_default_config(destination)
    except CommitSentinelError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc
    console.print(f"Wrote default config to {destination}")


@app.command()
def review(
    staged: Annotated[bool, typer.Option("--staged", help="Review staged changes.")] = False,
    commit: Annotated[str | None, typer.Option("--commit", help="Review a specific commit.")] = None,
    diff: Annotated[str | None, typer.Option("--diff", help="Review a diff patch file.")] = None,
    project_root: Annotated[
        str | None,
        typer.Option("--project-root", help="Target repository root for staged, commit, or patch review."),
    ] = None,
    config_path: Annotated[
        str | None,
        typer.Option("--config", help="Path to commitsentinel.yaml."),
    ] = None,
    no_interactive: Annotated[
        bool,
        typer.Option("--no-interactive", help="Disable the human review checkpoint."),
    ] = False,
    run_id: Annotated[
        str | None,
        typer.Option("--run-id", help="Stable run id for durable LangGraph interrupt/resume."),
    ] = None,
    engine: Annotated[
        str,
        typer.Option("--engine", help=ENGINE_HELP),
    ] = "langgraph",
    output_file: Annotated[
        str | None,
        typer.Option("--output-file", help="Optional path to write the rendered report."),
    ] = None,
    output_format: Annotated[
        str | None,
        typer.Option("--output-format", help="Output format: rich, json, or markdown."),
    ] = None,
    max_diff_lines: Annotated[
        int | None,
        typer.Option(
            "--max-diff-lines",
            min=1,
            help="Override review.max_diff_lines for this run. Useful for higher-context staged self-review without editing YAML.",
        ),
    ] = None,
    require_llm: Annotated[
        bool,
        typer.Option("--require-llm", help="Fail if a live LLM client cannot be built or used."),
    ] = False,
    tool_only_debug: Annotated[
        bool,
        typer.Option(
            "--tool-only-debug",
            help="Run without a live LLM only for debugging evidence collectors; report is marked incomplete.",
        ),
    ] = False,
) -> None:
    console = Console()
    try:
        if require_llm and tool_only_debug:
            raise ConfigurationError("`--require-llm` and `--tool-only-debug` cannot be combined.")
        discovered_path = resolve_config_path(config_path, Path.cwd())
        config = load_config(discovered_path)
        config = _apply_cli_overrides(
            config,
            output_format=output_format,
            output_file=output_file,
            max_diff_lines=max_diff_lines,
            require_live_llm=require_llm,
            allow_tool_only_debug=tool_only_debug,
        )
        _run_review_flow(
            console=console,
            config=config,
            staged=staged,
            commit=commit,
            diff=diff,
            project_root=project_root,
            engine=engine,
            interactive=not no_interactive,
            run_id=run_id,
        )
    except CommitSentinelError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc


@app.command("deepseek-review")
def deepseek_review(
    staged: Annotated[bool, typer.Option("--staged", help="Review staged changes.")] = False,
    commit: Annotated[str | None, typer.Option("--commit", help="Review a specific commit.")] = None,
    diff: Annotated[str | None, typer.Option("--diff", help="Review a diff patch file.")] = None,
    project_root: Annotated[
        str | None,
        typer.Option("--project-root", help="Target repository root for staged, commit, or patch review."),
    ] = None,
    config_path: Annotated[
        str | None,
        typer.Option("--config", help="Path to commitsentinel.yaml."),
    ] = None,
    no_interactive: Annotated[
        bool,
        typer.Option("--no-interactive", help="Disable the human review checkpoint."),
    ] = False,
    run_id: Annotated[
        str | None,
        typer.Option("--run-id", help="Stable run id for durable LangGraph interrupt/resume."),
    ] = None,
    engine: Annotated[
        str,
        typer.Option("--engine", help=ENGINE_HELP),
    ] = "langgraph",
    output_file: Annotated[
        str | None,
        typer.Option("--output-file", help="Optional path to write the rendered report."),
    ] = None,
    output_format: Annotated[
        str | None,
        typer.Option("--output-format", help="Output format: rich, json, or markdown."),
    ] = None,
    max_diff_lines: Annotated[
        int | None,
        typer.Option(
            "--max-diff-lines",
            min=1,
            help="Override review.max_diff_lines for this run. Useful for higher-context staged self-review without editing YAML.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="Optional DeepSeek model override; otherwise uses env/default."),
    ] = None,
) -> None:
    console = Console()
    try:
        discovered_path = resolve_config_path(config_path, Path.cwd())
        config = load_config(discovered_path)
        config = apply_deepseek_env_profile(config, model_override=model)
        config = _apply_cli_overrides(
            config,
            output_format=output_format,
            output_file=output_file,
            max_diff_lines=max_diff_lines,
            require_live_llm=True,
        )
        _run_review_flow(
            console=console,
            config=config,
            staged=staged,
            commit=commit,
            diff=diff,
            project_root=project_root,
            engine=engine,
            interactive=not no_interactive,
            run_id=run_id,
        )
    except CommitSentinelError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc


@app.command()
def resume(
    run_id: Annotated[
        str,
        typer.Argument(help="Stable LangGraph run id persisted by the native engine."),
    ],
    project_root: Annotated[
        str | None,
        typer.Option("--project-root", help="Target repository root that stores durable LangGraph runs."),
    ] = None,
    config_path: Annotated[
        str | None,
        typer.Option("--config", help="Path to commitsentinel.yaml."),
    ] = None,
    no_interactive: Annotated[
        bool,
        typer.Option("--no-interactive", help="Auto-continue an interrupted LangGraph run without prompting."),
    ] = False,
    output_file: Annotated[
        str | None,
        typer.Option("--output-file", help="Optional path to write the rendered report."),
    ] = None,
    output_format: Annotated[
        str | None,
        typer.Option("--output-format", help="Output format: rich, json, or markdown."),
    ] = None,
) -> None:
    console = Console()
    try:
        discovered_path = resolve_config_path(config_path, Path.cwd())
        config = load_config(discovered_path)
        config = _apply_cli_overrides(
            config,
            output_format=output_format,
            output_file=output_file,
        )
        project_root_path = Path(project_root).expanduser().resolve() if project_root else Path.cwd()
        engine = LangGraphReviewEngine(llm=None)
        verdict = engine.resume_review(
            project_root=project_root_path,
            run_id=run_id,
            interactive=not no_interactive,
            console=console,
        )
        console.print(f"[dim]Resumed LangGraph run id: {run_id}[/dim]")
        render_to_console(verdict, config.review.output_format, console)
        if config.review.output_file:
            write_report(verdict, config.review.output_format, config.review.output_file)
        raise typer.Exit(code=0 if verdict.review_passed else 1)
    except CommitSentinelError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2) from exc
