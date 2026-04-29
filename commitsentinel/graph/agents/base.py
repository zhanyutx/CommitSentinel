"""Shared agent utilities."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError

from commitsentinel.diff.models import DiffContext
from commitsentinel.errors import LiveLLMRequiredError
from commitsentinel.llm import coerce_live_llm_client, describe_llm_runtime
from commitsentinel.models.evidence import EvidenceBundle
from commitsentinel.models.findings import Issue, Severity

MODEL_T = TypeVar("MODEL_T", bound=BaseModel)


@dataclass(slots=True)
class StructuredInvocationResult:
    result: BaseModel | None
    warnings: list[str]


class StructuredInvocationError(Exception):
    def __init__(
        self,
        *,
        request_strategy: str,
        failure_stage: str,
        cause: Exception,
    ) -> None:
        super().__init__(str(cause))
        self.request_strategy = request_strategy
        self.failure_stage = failure_stage
        self.cause = cause


def _format_changed_file(item) -> str:
    suffix = ""
    if item.change_type != "modified":
        suffix = f" ({item.change_type})"
    return f"{item.path}{suffix}"


def summarize_diff_context(diff_context: DiffContext) -> str:
    changed = ", ".join(_format_changed_file(item) for item in diff_context.changed_files[:10]) or "no files"
    return (
        f"Source: {diff_context.source}\n"
        f"Changed files: {changed}\n"
        f"Additions: {diff_context.total_additions}\n"
        f"Deletions: {diff_context.total_deletions}\n"
        f"Prompt diff lines: {diff_context.review_diff_lines}/{diff_context.total_diff_lines or diff_context.review_diff_lines}\n"
        f"Warnings: {diff_context.warnings}\n"
        "Raw diff:\n"
        f"{diff_context.review_diff}"
    )


def format_evidence_bundle(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None:
        return "Evidence bundle: none"
    return f"Evidence bundle:\n{evidence_bundle.model_dump_json(indent=2)}"


def severity_from_code(code: str) -> Severity:
    if code.startswith("E"):
        return Severity.MEDIUM
    if code.startswith("W"):
        return Severity.LOW
    return Severity.INFO


def invoke_structured_model(
    llm: object | None,
    prompt: str,
    schema: type[MODEL_T],
    *,
    require_success: bool = False,
    failure_context: str = "LLM call",
) -> StructuredInvocationResult:
    if llm is None:
        if require_success:
            raise LiveLLMRequiredError(f"{failure_context} requires a live LLM client, but none is configured.")
        return StructuredInvocationResult(result=None, warnings=[])

    live_client = coerce_live_llm_client(llm)
    failures: list[StructuredInvocationError] = []

    for request_strategy in live_client.runtime.strategy_order:
        try:
            result = _invoke_with_strategy(
                live_client.client,
                prompt,
                schema,
                request_strategy=request_strategy,
            )
            warnings: list[str] = []
            if failures:
                warnings.append(
                    "Live LLM fallback during "
                    f"{failure_context} recovered after earlier failures "
                    f"({describe_llm_runtime(live_client.runtime, request_strategy=request_strategy, failure_stage=failures[-1].failure_stage, attempted_strategies=live_client.runtime.strategy_order, fallback_suppressed=live_client.runtime.fallback_suppressed)})."
                )
            return StructuredInvocationResult(result=result, warnings=warnings)
        except StructuredInvocationError as exc:
            failures.append(exc)

    final_failure = failures[-1]
    diagnostic = (
        "Live LLM failure during "
        f"{failure_context} "
        f"({describe_llm_runtime(live_client.runtime, request_strategy=final_failure.request_strategy, failure_stage=final_failure.failure_stage, attempted_strategies=live_client.runtime.strategy_order, fallback_suppressed=live_client.runtime.fallback_suppressed)}): "
        f"{final_failure}"
    )
    if require_success:
        raise LiveLLMRequiredError(diagnostic) from final_failure.cause
    return StructuredInvocationResult(result=None, warnings=[diagnostic])


def _invoke_with_strategy(
    llm: object,
    prompt: str,
    schema: type[MODEL_T],
    *,
    request_strategy: str,
) -> MODEL_T:
    if request_strategy == "prompt_json":
        return _invoke_prompt_json(llm, prompt, schema)
    if not hasattr(llm, "with_structured_output"):
        raise StructuredInvocationError(
            request_strategy=request_strategy,
            failure_stage="structured_output_setup",
            cause=RuntimeError("client does not expose with_structured_output"),
        )

    try:
        structured = llm.with_structured_output(schema, method=request_strategy)
    except Exception as exc:
        raise StructuredInvocationError(
            request_strategy=request_strategy,
            failure_stage="structured_output_setup",
            cause=exc,
        ) from exc

    try:
        response = structured.invoke(prompt)
    except Exception as exc:
        raise StructuredInvocationError(
            request_strategy=request_strategy,
            failure_stage="structured_output_invoke",
            cause=exc,
        ) from exc

    try:
        return schema.model_validate(response)
    except ValidationError as exc:
        raise StructuredInvocationError(
            request_strategy=request_strategy,
            failure_stage="structured_output_validate",
            cause=exc,
        ) from exc


def _invoke_prompt_json(
    llm: object,
    prompt: str,
    schema: type[MODEL_T],
) -> MODEL_T:
    try:
        response = llm.invoke(prompt)
    except Exception as exc:
        raise StructuredInvocationError(
            request_strategy="prompt_json",
            failure_stage="raw_invoke",
            cause=exc,
        ) from exc

    try:
        return _parse_json_response(response, schema)
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        raise StructuredInvocationError(
            request_strategy="prompt_json",
            failure_stage="response_parse",
            cause=exc,
        ) from exc


def _parse_json_response(response: object, schema: type[MODEL_T]) -> MODEL_T:
    content = getattr(response, "content", response)
    if isinstance(content, list):
        content = "".join(str(item) for item in content)
    if not isinstance(content, str):
        raise TypeError("response content is not a string")

    match = re.search(r"```json\s*(\{.*\})\s*```", content, flags=re.DOTALL)
    candidate = match.group(1) if match else content
    return schema.model_validate(json.loads(candidate))


def merge_warning_lists(*warning_lists: list[str]) -> list[str]:
    merged: list[str] = []
    for warnings in warning_lists:
        for warning in warnings:
            if warning and warning not in merged:
                merged.append(warning)
    return merged


def make_issue(
    *,
    file: str,
    line: int | None,
    category: str,
    description: str,
    severity: Severity,
    agent: str,
    evidence: list[str] | None = None,
    confidence: Literal["high", "medium", "low"] = "medium",
    source: Literal["deterministic", "tool", "llm", "hybrid"] = "tool",
    evidence_type: list[str] | None = None,
    suggested_fix: str | None = None,
    suggested_tests: list[str] | None = None,
    uncertainty: str | None = None,
) -> Issue:
    return Issue(
        file=file,
        line=line,
        category=category,
        description=description,
        severity=severity,
        agent=agent,
        evidence=evidence or [],
        confidence=confidence,
        source=source,
        evidence_type=evidence_type or [],
        suggested_fix=suggested_fix,
        suggested_tests=suggested_tests or [],
        uncertainty=uncertainty,
    )
