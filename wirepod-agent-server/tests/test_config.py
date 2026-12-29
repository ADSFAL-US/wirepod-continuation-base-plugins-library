from __future__ import annotations

from app.config import (
    DEFAULT_MAX_TOOL_ROUNDS,
    DEFAULT_SYSTEM_PROMPT,
    AgentSettings,
)


def test_defaults_when_values_empty() -> None:
    settings = AgentSettings.from_values({})

    assert settings.provider == ""
    assert settings.api_key == ""
    assert settings.system_prompt == DEFAULT_SYSTEM_PROMPT
    assert settings.max_tool_rounds == DEFAULT_MAX_TOOL_ROUNDS


def test_values_are_coerced_safely() -> None:
    settings = AgentSettings.from_values(
        {
            "provider": "openai",
            "model": "gpt-test",
            "api_key": "sk",
            "base_url": "http://x",
            "system_prompt": "prompt",
            "max_tool_rounds": 9,
        }
    )

    assert settings.provider == "openai"
    assert settings.model == "gpt-test"
    assert settings.api_key == "sk"
    assert settings.base_url == "http://x"
    assert settings.system_prompt == "prompt"
    assert settings.max_tool_rounds == 9


def test_invalid_values_fall_back() -> None:
    settings = AgentSettings.from_values(
        {
            "provider": 42,
            "api_key": None,
            "system_prompt": 1,
            "max_tool_rounds": "many",
        }
    )

    assert settings.provider == ""
    assert settings.api_key == ""
    assert settings.system_prompt == DEFAULT_SYSTEM_PROMPT
    assert settings.max_tool_rounds == DEFAULT_MAX_TOOL_ROUNDS
