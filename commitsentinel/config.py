"""Configuration models and loader."""

from __future__ import annotations

from pathlib import Path
from typing import Literal
import os

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

from commitsentinel.constants import (
    DEFAULT_CONFIG_FILENAME,
    DEEPSEEK_DEFAULT_BASE_URL,
    DEEPSEEK_DEFAULT_MODEL,
    DEEPSEEK_ENV_API_KEY,
    DEEPSEEK_ENV_BASE_URL,
    DEEPSEEK_ENV_MODEL,
    ENV_API_KEY,
)
from commitsentinel.errors import ConfigurationError


LLMProvider = Literal["auto", "openai", "deepseek", "ollama", "compatible"]
StructuredOutputStrategy = Literal["auto", "function_calling", "json_schema", "json_mode", "prompt_json"]


class LLMConfig(BaseModel):
    provider: LLMProvider = "deepseek"
    base_url: str = DEEPSEEK_DEFAULT_BASE_URL
    api_key: str = "${DEEPSEEK_API_KEY}"
    model: str = DEEPSEEK_DEFAULT_MODEL
    structured_output_strategy: StructuredOutputStrategy = "auto"
    temperature: float = 0.1
    max_tokens: int = 4096


class SeverityWeights(BaseModel):
    critical: float = 4.0
    high: float = 3.0
    medium: float = 2.0
    low: float = 1.0
    info: float = 0.25


class AgentWeights(BaseModel):
    logic_auditor: float = 1.0
    hallucination_hunter: float = 1.2
    security_scanner: float = 1.4
    consistency_checker: float = 0.8
    test_coverage_assessor: float = 1.0


class ScoringWeights(BaseModel):
    severities: SeverityWeights = Field(default_factory=SeverityWeights)
    agents: AgentWeights = Field(default_factory=AgentWeights)


class ReviewConfig(BaseModel):
    verdict_threshold: float = 4.0
    enable_human_in_loop: bool = True
    parallel_agents: bool = True
    require_live_llm: bool = True
    allow_tool_only_debug: bool = False
    output_format: Literal["rich", "json", "markdown"] = "rich"
    output_file: str | None = None
    max_diff_lines: int = 600
    scoring_weights: ScoringWeights = Field(default_factory=ScoringWeights)


class ToolsConfig(BaseModel):
    semgrep_ruleset: str = "p/default"
    pylint_enabled: bool = True
    ruff_enabled: bool = True
    bandit_enabled: bool = True
    coverage_run_enabled: bool = False


class SentinelConfig(BaseModel):
    llm: LLMConfig = Field(default_factory=LLMConfig)
    review: ReviewConfig = Field(default_factory=ReviewConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)

    @model_validator(mode="after")
    def validate_threshold(self) -> "SentinelConfig":
        if self.review.verdict_threshold < 0:
            raise ValueError("review.verdict_threshold must be non-negative")
        if self.review.max_diff_lines <= 0:
            raise ValueError("review.max_diff_lines must be positive")
        return self


DEFAULT_CONFIG = SentinelConfig()

DEFAULT_CONFIG_TEMPLATE = """llm:
  provider: "deepseek"
  base_url: "https://api.deepseek.com"
  # Resolved from DEEPSEEK_API_KEY at runtime; do not commit real API keys.
  api_key: "${DEEPSEEK_API_KEY}"
  model: "deepseek-v4-flash"
  structured_output_strategy: "auto"
  temperature: 0.1
  max_tokens: 4096

review:
  verdict_threshold: 4.0
  enable_human_in_loop: true
  # Legacy compatibility field kept so older configs still load.
  # No supported engine reads this flag; LangGraph review remains graph-parallel.
  parallel_agents: true
  # Formal reviews require a live LLM by default. Use CLI `--tool-only-debug`
  # only when debugging evidence collectors.
  require_live_llm: true
  allow_tool_only_debug: false
  output_format: "rich"
  output_file: null
  # For one-off higher-context staged self-review, prefer CLI `--max-diff-lines` over editing YAML.
  max_diff_lines: 600
  scoring_weights:
    severities:
      critical: 4.0
      high: 3.0
      medium: 2.0
      low: 1.0
      info: 0.25
    agents:
      logic_auditor: 1.0
      hallucination_hunter: 1.2
      security_scanner: 1.4
      consistency_checker: 0.8
      test_coverage_assessor: 1.0

tools:
  semgrep_ruleset: "p/default"
  pylint_enabled: true
  ruff_enabled: true
  bandit_enabled: true
  coverage_run_enabled: false
"""


def resolve_config_path(explicit_path: str | None = None, cwd: Path | None = None) -> Path | None:
    if explicit_path:
        return Path(explicit_path).expanduser().resolve()
    search_root = cwd or Path.cwd()
    candidate = search_root / DEFAULT_CONFIG_FILENAME
    return candidate if candidate.exists() else None


def load_config(path: str | Path | None = None) -> SentinelConfig:
    payload: dict = {}
    if path is not None:
        config_path = Path(path).expanduser().resolve()
        if not config_path.exists():
            raise ConfigurationError(f"Config file not found: {config_path}")
        try:
            payload = yaml.safe_load(config_path.read_text()) or {}
        except OSError as exc:
            raise ConfigurationError(f"Failed to read config file: {config_path}") from exc
        except yaml.YAMLError as exc:
            raise ConfigurationError(f"Invalid YAML in config file: {config_path}") from exc

    env_api_key = os.environ.get(ENV_API_KEY) or os.environ.get(DEEPSEEK_ENV_API_KEY)
    if env_api_key:
        payload.setdefault("llm", {})
        payload["llm"]["api_key"] = env_api_key
    if os.environ.get(DEEPSEEK_ENV_BASE_URL):
        payload.setdefault("llm", {})
        payload["llm"]["base_url"] = os.environ[DEEPSEEK_ENV_BASE_URL]
    if os.environ.get(DEEPSEEK_ENV_MODEL):
        payload.setdefault("llm", {})
        payload["llm"]["model"] = os.environ[DEEPSEEK_ENV_MODEL]

    try:
        config = SentinelConfig.model_validate(payload)
        if config.llm.api_key == "${DEEPSEEK_API_KEY}" and config.review.require_live_llm:
            raise ConfigurationError(
                f"{DEEPSEEK_ENV_API_KEY} or {ENV_API_KEY} is required for DeepSeek-backed live review."
            )
        return config
    except ValidationError as exc:
        raise ConfigurationError(str(exc)) from exc


def write_default_config(destination: Path) -> None:
    if destination.exists():
        raise ConfigurationError(f"Refusing to overwrite existing config: {destination}")
    destination.write_text(DEFAULT_CONFIG_TEMPLATE)


def apply_deepseek_env_profile(
    config: SentinelConfig,
    *,
    model_override: str | None = None,
) -> SentinelConfig:
    api_key = os.environ.get(DEEPSEEK_ENV_API_KEY)
    if not api_key:
        raise ConfigurationError(
            f"{DEEPSEEK_ENV_API_KEY} is required for DeepSeek-backed live review."
        )

    llm = config.llm.model_copy(
        update={
            "provider": "deepseek",
            "base_url": os.environ.get(DEEPSEEK_ENV_BASE_URL, DEEPSEEK_DEFAULT_BASE_URL),
            "api_key": api_key,
            "model": model_override or os.environ.get(DEEPSEEK_ENV_MODEL, DEEPSEEK_DEFAULT_MODEL),
        }
    )
    review = config.review.model_copy(
        update={"require_live_llm": True, "allow_tool_only_debug": False}
    )
    return config.model_copy(update={"llm": llm, "review": review})
