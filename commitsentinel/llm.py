"""LLM client factory and runtime metadata helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from commitsentinel.config import LLMConfig, SentinelConfig
from commitsentinel.errors import EngineUnavailableError

ResolvedStructuredOutputStrategy = str

_AUTO_STRATEGIES_BY_PROVIDER: dict[str, tuple[ResolvedStructuredOutputStrategy, ...]] = {
    "openai": ("function_calling", "json_schema", "json_mode", "prompt_json"),
    "deepseek": ("function_calling", "json_mode", "prompt_json"),
    "ollama": ("json_mode", "prompt_json"),
    "compatible": ("function_calling", "json_mode", "prompt_json"),
    "unknown": ("function_calling", "prompt_json"),
}


@dataclass(slots=True, frozen=True)
class LLMRuntimeProfile:
    provider: str
    model: str
    requested_strategy: str
    strategy_order: tuple[ResolvedStructuredOutputStrategy, ...]
    fallback_suppressed: bool


@dataclass(slots=True, frozen=True)
class LiveLLMClient:
    client: object
    runtime: LLMRuntimeProfile


def build_llm(config: SentinelConfig) -> LiveLLMClient:
    try:
        from langchain_openai import ChatOpenAI
    except ImportError as exc:
        raise EngineUnavailableError(
            "langchain-openai is required to build the review LLM client."
        ) from exc

    runtime = resolve_llm_runtime(config)
    client = ChatOpenAI(
        base_url=config.llm.base_url,
        api_key=config.llm.api_key,
        model=config.llm.model,
        temperature=config.llm.temperature,
        max_tokens=config.llm.max_tokens,
    )
    return LiveLLMClient(client=client, runtime=runtime)


def resolve_llm_runtime(config: SentinelConfig) -> LLMRuntimeProfile:
    provider = infer_llm_provider(config.llm)
    requested_strategy = config.llm.structured_output_strategy
    if requested_strategy == "auto":
        strategy_order = _AUTO_STRATEGIES_BY_PROVIDER.get(provider, _AUTO_STRATEGIES_BY_PROVIDER["compatible"])
        fallback_suppressed = False
    else:
        strategy_order = (requested_strategy,)
        fallback_suppressed = True
    return LLMRuntimeProfile(
        provider=provider,
        model=config.llm.model,
        requested_strategy=requested_strategy,
        strategy_order=strategy_order,
        fallback_suppressed=fallback_suppressed,
    )


def infer_llm_provider(config: LLMConfig) -> str:
    if config.provider != "auto":
        return config.provider

    base_url = config.base_url.lower()
    model = config.model.lower()

    if "deepseek" in base_url or model.startswith("deepseek"):
        return "deepseek"
    if "openai" in base_url or model.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai"
    if "localhost:11434" in base_url or "ollama" in base_url:
        return "ollama"
    return "compatible"


def coerce_live_llm_client(llm: object) -> LiveLLMClient:
    if isinstance(llm, LiveLLMClient):
        return llm

    model = getattr(llm, "model_name", getattr(llm, "model", llm.__class__.__name__))
    strategy_order = ("function_calling", "prompt_json") if hasattr(llm, "with_structured_output") else ("prompt_json",)
    runtime = LLMRuntimeProfile(
        provider=str(getattr(llm, "provider", "unknown")),
        model=str(model),
        requested_strategy="auto",
        strategy_order=strategy_order,
        fallback_suppressed=False,
    )
    return LiveLLMClient(client=llm, runtime=runtime)


def describe_llm_runtime(
    runtime: LLMRuntimeProfile,
    *,
    request_strategy: str | None = None,
    failure_stage: str | None = None,
    attempted_strategies: tuple[str, ...] | None = None,
    fallback_suppressed: bool | None = None,
) -> str:
    parts = [
        f"provider={runtime.provider}",
        f"model={runtime.model}",
        f"request_strategy={request_strategy or runtime.requested_strategy}",
    ]
    if failure_stage:
        parts.append(f"failure_stage={failure_stage}")
    if attempted_strategies:
        parts.append(f"attempted_strategies={','.join(attempted_strategies)}")
    if fallback_suppressed is not None:
        parts.append(f"fallback_suppressed={str(fallback_suppressed).lower()}")
    return ", ".join(parts)


def describe_llm_config(config: SentinelConfig, *, failure_stage: str | None = None) -> str:
    runtime = resolve_llm_runtime(config)
    return describe_llm_runtime(runtime, failure_stage=failure_stage, fallback_suppressed=runtime.fallback_suppressed)
