from __future__ import annotations

from pathlib import Path

import pytest

from commitsentinel.config import DEFAULT_CONFIG, apply_deepseek_env_profile, load_config, resolve_config_path
from commitsentinel.constants import (
    DEFAULT_CONFIG_FILENAME,
    DEEPSEEK_ENV_API_KEY,
    DEEPSEEK_ENV_BASE_URL,
    DEEPSEEK_ENV_MODEL,
    ENV_API_KEY,
)
from commitsentinel.errors import ConfigurationError


def test_load_config_uses_defaults_without_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_API_KEY, raising=False)
    monkeypatch.setenv(DEEPSEEK_ENV_API_KEY, "deepseek-secret")

    config = load_config()

    assert config.llm.provider == "deepseek"
    assert config.llm.base_url == "https://api.deepseek.com"
    assert config.llm.api_key == "deepseek-secret"
    assert config.llm.model == "deepseek-v4-flash"
    assert config.llm.structured_output_strategy == "auto"
    assert config.llm.max_tokens == 4096
    assert DEFAULT_CONFIG.llm.max_tokens == 4096
    assert config.review.max_diff_lines == 600
    assert config.review.output_format == "rich"
    assert config.review.require_live_llm is True
    assert config.review.allow_tool_only_debug is False
    assert config.tools.pylint_enabled is True
    assert config.tools.ruff_enabled is True
    assert config.tools.bandit_enabled is True
    assert DEFAULT_CONFIG.tools.ruff_enabled is True
    assert DEFAULT_CONFIG.tools.bandit_enabled is True


def test_load_config_env_api_key_overrides_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "commitsentinel.yaml"
    config_path.write_text(
        "\n".join(
            [
                "llm:",
                '  api_key: "from-file"',
                '  model: "custom-model"',
                "review:",
                "  verdict_threshold: 5.5",
            ]
        )
    )
    monkeypatch.setenv(ENV_API_KEY, "from-env")

    config = load_config(config_path)

    assert config.llm.api_key == "from-env"
    assert config.llm.model == "custom-model"
    assert config.review.verdict_threshold == 5.5


def test_load_config_deepseek_env_overrides_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_API_KEY, raising=False)
    monkeypatch.setenv(DEEPSEEK_ENV_API_KEY, "deepseek-secret")
    monkeypatch.setenv(DEEPSEEK_ENV_BASE_URL, "https://api.deepseek.example")
    monkeypatch.setenv(DEEPSEEK_ENV_MODEL, "deepseek-v4-pro")

    config = load_config()

    assert config.llm.provider == "deepseek"
    assert config.llm.api_key == "deepseek-secret"
    assert config.llm.base_url == "https://api.deepseek.example"
    assert config.llm.model == "deepseek-v4-pro"


def test_load_config_requires_deepseek_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_API_KEY, raising=False)
    monkeypatch.delenv(DEEPSEEK_ENV_API_KEY, raising=False)

    with pytest.raises(ConfigurationError, match=DEEPSEEK_ENV_API_KEY):
        load_config()


def test_resolve_config_path_discovers_default_file(tmp_path: Path) -> None:
    config_path = tmp_path / DEFAULT_CONFIG_FILENAME
    config_path.write_text("review:\n  max_diff_lines: 123\n")

    resolved = resolve_config_path(cwd=tmp_path)

    assert resolved == config_path


def test_load_config_rejects_invalid_values(tmp_path: Path) -> None:
    config_path = tmp_path / "invalid.yaml"
    config_path.write_text("review:\n  max_diff_lines: 0\n")

    with pytest.raises(ConfigurationError):
        load_config(config_path)


def test_apply_deepseek_env_profile_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ENV_API_KEY, raising=False)
    monkeypatch.delenv(DEEPSEEK_ENV_API_KEY, raising=False)

    with pytest.raises(ConfigurationError):
        apply_deepseek_env_profile(DEFAULT_CONFIG)


def test_apply_deepseek_env_profile_uses_env_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DEEPSEEK_ENV_API_KEY, "deepseek-secret")
    monkeypatch.setenv(DEEPSEEK_ENV_BASE_URL, "https://api.deepseek.example")
    monkeypatch.setenv(DEEPSEEK_ENV_MODEL, "deepseek-v4-pro")

    config = apply_deepseek_env_profile(load_config())

    assert config.llm.api_key == "deepseek-secret"
    assert config.llm.provider == "deepseek"
    assert config.llm.base_url == "https://api.deepseek.example"
    assert config.llm.model == "deepseek-v4-pro"
    assert config.review.require_live_llm is True
    assert config.review.allow_tool_only_debug is False
