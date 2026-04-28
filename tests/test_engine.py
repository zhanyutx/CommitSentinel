from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from commitsentinel.config import DEFAULT_CONFIG
from commitsentinel.constants import REVIEW_MODE_TOOL_ONLY_DEBUG, TOOL_ONLY_DEBUG_WARNING
from commitsentinel.diff.parser import parse_diff_text
from commitsentinel.errors import ConfigurationError
from commitsentinel.graph.checkpoints import LangGraphRunStore
from commitsentinel.graph.graph import LangGraphReviewEngine
from commitsentinel.graph.nodes.human_loop import HumanInterruptPayload
from commitsentinel.graph.state import build_initial_state
from commitsentinel.models.verdict import VerdictReport


def test_langgraph_engine_runs_non_interactive_end_to_end(
    tmp_path: Path,
) -> None:
    file_path = tmp_path / "sample.py"
    file_path.write_text(
        "\n".join(
            [
                "import math",
                "import definitely_missing_package",
                "",
                "def BadFunction(value):",
                '    api_key = "real_secret_12345"',
                '    print("debug")',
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
            "@@ -0,0 +1,7 @@",
            "+import math",
            "+import definitely_missing_package",
            "+",
            "+def BadFunction(value):",
            '+    api_key = "real_secret_12345"',
            '+    print("debug")',
            "+    return math.sqrt(value, 2) + math.not_real()",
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
            "review": DEFAULT_CONFIG.review.model_copy(
                update={
                    "allow_tool_only_debug": True,
                    "parallel_agents": False,
                    "verdict_threshold": 2.5,
                }
            ),
        }
    )

    verdict = LangGraphReviewEngine(llm=None).run_review(
        diff_context=diff_context,
        config=config,
        interactive=False,
    )

    assert verdict.engine == "langgraph"
    assert verdict.review_mode == REVIEW_MODE_TOOL_ONLY_DEBUG
    assert verdict.human_context == []
    assert verdict.review_passed is False
    assert verdict.full_findings.flatten_issues()
    assert any(issue.agent == "hallucination_hunter" for issue in verdict.priority_findings)
    assert any("CommitSentinel only supports the native LangGraph engine" in warning for warning in verdict.tooling_warnings)
    assert TOOL_ONLY_DEBUG_WARNING in verdict.tooling_warnings


def test_langgraph_engine_fails_fast_without_llm_for_formal_review(tmp_path: Path) -> None:
    diff_context = _build_sample_diff_context(tmp_path)
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            )
        }
    )

    with pytest.raises(ConfigurationError, match="Live LLM review is required for formal review"):
        LangGraphReviewEngine(llm=None).run_review(
            diff_context=diff_context,
            config=config,
            interactive=False,
        )


def test_langgraph_engine_ignores_legacy_require_live_llm_false_for_formal_review(
    tmp_path: Path,
) -> None:
    diff_context = _build_sample_diff_context(tmp_path)
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            ),
            "review": DEFAULT_CONFIG.review.model_copy(
                update={"require_live_llm": False, "allow_tool_only_debug": False}
            ),
        }
    )

    with pytest.raises(ConfigurationError, match="Live LLM review is required for formal review"):
        LangGraphReviewEngine(llm=None).run_review(
            diff_context=diff_context,
            config=config,
            interactive=False,
        )


def test_langgraph_graph_interrupts_then_resumes_after_dismiss(tmp_path: Path) -> None:
    diff_context = _build_sample_diff_context(tmp_path)
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            ),
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )
    engine = LangGraphReviewEngine(llm=None)
    compiled = engine._build_graph()
    state = build_initial_state(
        diff_context=diff_context,
        config=config,
        interactive=True,
        engine=engine.name,
    )
    thread_id = str(uuid4())
    graph_config = {"configurable": {"thread_id": thread_id}}

    result = compiled.invoke(state, config=graph_config)
    payload = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))

    assert payload.issues

    from langgraph.types import Command

    first_issue = payload.issues[0]
    result = compiled.invoke(
        Command(
            resume={
                "action": "dismiss",
                "target_agent": first_issue.target_agent,
                "target_issue_index": first_issue.target_issue_index,
            }
        ),
        config=graph_config,
    )
    payload_after_dismiss = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))

    assert all(
        not (
            item.target_agent == first_issue.target_agent
            and item.target_issue_index == first_issue.target_issue_index
        )
        for item in payload_after_dismiss.issues
    )

    final_state = compiled.invoke(Command(resume={"action": "continue"}), config=graph_config)
    verdict = VerdictReport.model_validate(final_state["verdict"])

    assert verdict.engine == "langgraph"
    assert all(
        not (
            issue.agent == first_issue.target_agent
            and issue.description == first_issue.description
        )
        for issue in verdict.priority_findings
    )


def test_langgraph_graph_interrupts_then_resumes_after_context_note(tmp_path: Path) -> None:
    diff_context = _build_sample_diff_context(tmp_path)
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            ),
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )
    engine = LangGraphReviewEngine(llm=None)
    compiled = engine._build_graph()
    state = build_initial_state(
        diff_context=diff_context,
        config=config,
        interactive=True,
        engine=engine.name,
    )
    thread_id = str(uuid4())
    graph_config = {"configurable": {"thread_id": thread_id}}

    result = compiled.invoke(state, config=graph_config)
    _ = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))

    from langgraph.types import Command

    note = "Known fixture issue for HITL test."
    result = compiled.invoke(
        Command(resume={"action": "add_context", "context_note": note}),
        config=graph_config,
    )
    payload_after_context = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))

    assert payload_after_context.issues

    final_state = compiled.invoke(Command(resume={"action": "continue"}), config=graph_config)
    verdict = VerdictReport.model_validate(final_state["verdict"])

    assert verdict.human_context == [note]
    assert note not in verdict.analysis_notes


def test_langgraph_resume_review_restores_persisted_interrupt_from_disk(tmp_path: Path) -> None:
    diff_context = _build_sample_diff_context(tmp_path)
    config = DEFAULT_CONFIG.model_copy(
        update={
            "tools": DEFAULT_CONFIG.tools.model_copy(
                update={"pylint_enabled": False, "coverage_run_enabled": False}
            ),
            "review": DEFAULT_CONFIG.review.model_copy(update={"allow_tool_only_debug": True}),
        }
    )
    run_id = "durable-hitl-run"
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
    graph_config = {"configurable": {"thread_id": run_id}}

    result = compiled.invoke(state, config=graph_config)
    payload = HumanInterruptPayload.model_validate(engine._extract_interrupt_payload(result))
    run_store.update_run(
        run_id,
        status="interrupted",
        interactive=True,
        latest_interrupt=payload.model_dump(mode="json"),
        last_error=None,
    )

    resumed_verdict = LangGraphReviewEngine(llm=None).resume_review(
        project_root=tmp_path,
        run_id=run_id,
        interactive=False,
    )

    assert resumed_verdict.engine == "langgraph"
    assert resumed_verdict.priority_findings
    assert run_store.load_run(run_id).status == "completed"

def _build_sample_diff_context(tmp_path: Path):
    file_path = tmp_path / "sample.py"
    file_path.write_text(
        "\n".join(
            [
                "import math",
                "import definitely_missing_package",
                "",
                "def BadFunction(value):",
                '    api_key = "real_secret_12345"',
                '    print("debug")',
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
            "@@ -0,0 +1,7 @@",
            "+import math",
            "+import definitely_missing_package",
            "+",
            "+def BadFunction(value):",
            '+    api_key = "real_secret_12345"',
            '+    print("debug")',
            "+    return math.sqrt(value, 2) + math.not_real()",
        ]
    )
    return parse_diff_text(
        raw_diff,
        project_root=tmp_path,
        source="patch",
        max_diff_lines=100,
    )
