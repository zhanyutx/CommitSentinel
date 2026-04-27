from __future__ import annotations

import pytest

from commitsentinel.errors import LiveLLMRequiredError
from commitsentinel.graph.agents.base import invoke_structured_model
from commitsentinel.llm import LLMRuntimeProfile, LiveLLMClient
from commitsentinel.models.findings import LogicFindings


class _FakeStructuredInvoker:
    def __init__(self, response) -> None:
        self.response = response

    def invoke(self, prompt: str):
        return self.response


class _FakeLLM:
    def __init__(self, *, structured_response=None, raw_response=None, failing_methods: set[str] | None = None) -> None:
        self.structured_response = structured_response
        self.raw_response = raw_response
        self.failing_methods = failing_methods or set()
        self.called_methods: list[str] = []

    def with_structured_output(self, schema, method: str):
        self.called_methods.append(method)
        if method in self.failing_methods:
            raise RuntimeError(f"{method} unsupported")
        return _FakeStructuredInvoker(self.structured_response)

    def invoke(self, prompt: str):
        return self.raw_response


def test_invoke_structured_model_uses_provider_default_strategy_for_ollama() -> None:
    fake_llm = _FakeLLM(
        structured_response=LogicFindings(
            issues=[],
            confidence=0.5,
            summary="json mode worked",
            warnings=[],
        )
    )
    live_client = LiveLLMClient(
        client=fake_llm,
        runtime=LLMRuntimeProfile(
            provider="ollama",
            model="qwen2.5-coder:7b",
            requested_strategy="auto",
            strategy_order=("json_mode", "prompt_json"),
            fallback_suppressed=False,
        ),
    )

    result = invoke_structured_model(live_client, "prompt", LogicFindings)

    assert fake_llm.called_methods == ["json_mode"]
    assert result.result is not None
    assert result.result.summary == "json mode worked"
    assert result.warnings == []


def test_invoke_structured_model_falls_back_to_prompt_json_with_warning() -> None:
    fallback_payload = LogicFindings(
        issues=[],
        confidence=0.4,
        summary="prompt fallback worked",
        warnings=[],
    ).model_dump_json()
    fake_llm = _FakeLLM(raw_response=fallback_payload, failing_methods={"json_mode"})
    live_client = LiveLLMClient(
        client=fake_llm,
        runtime=LLMRuntimeProfile(
            provider="ollama",
            model="qwen2.5-coder:7b",
            requested_strategy="auto",
            strategy_order=("json_mode", "prompt_json"),
            fallback_suppressed=False,
        ),
    )

    result = invoke_structured_model(
        live_client,
        "prompt",
        LogicFindings,
        failure_context="Logic Auditor LLM call",
    )

    assert fake_llm.called_methods == ["json_mode"]
    assert result.result is not None
    assert result.result.summary == "prompt fallback worked"
    assert any("provider=ollama" in warning for warning in result.warnings)
    assert any("request_strategy=prompt_json" in warning for warning in result.warnings)


def test_invoke_structured_model_raises_diagnostic_when_all_strategies_fail() -> None:
    fake_llm = _FakeLLM(raw_response="not-json", failing_methods={"json_mode"})
    live_client = LiveLLMClient(
        client=fake_llm,
        runtime=LLMRuntimeProfile(
            provider="ollama",
            model="qwen2.5-coder:7b",
            requested_strategy="auto",
            strategy_order=("json_mode", "prompt_json"),
            fallback_suppressed=False,
        ),
    )

    with pytest.raises(LiveLLMRequiredError) as exc_info:
        invoke_structured_model(
            live_client,
            "prompt",
            LogicFindings,
            require_success=True,
            failure_context="Logic Auditor LLM call",
        )

    message = str(exc_info.value)
    assert "provider=ollama" in message
    assert "model=qwen2.5-coder:7b" in message
    assert "request_strategy=prompt_json" in message
    assert "failure_stage=response_parse" in message
