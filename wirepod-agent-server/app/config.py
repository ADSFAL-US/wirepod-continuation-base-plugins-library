from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PLUGIN_NAME = "wirepod-agent-server"
DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_PLUGIN_PORT = 8000
DEFAULT_TTS_URL = "http://wirepod-tts:8000"
DEFAULT_SYSTEM_PROMPT = "Ты — голосовой ассистент робота Vector. Отвечай кратко и по делу."
DEFAULT_MAX_TOOL_ROUNDS = 5


@dataclass(frozen=True)
class AgentSettings:
    provider: str = ""
    model: str = ""
    api_key: str = ""
    base_url: str = ""
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    max_tool_rounds: int = DEFAULT_MAX_TOOL_ROUNDS
    speak_responses: bool = True

    @classmethod
    def from_values(cls, values: dict[str, Any]) -> AgentSettings:
        max_rounds_value = values.get("max_tool_rounds", DEFAULT_MAX_TOOL_ROUNDS)
        max_rounds = (
            max_rounds_value
            if isinstance(max_rounds_value, int)
            and not isinstance(max_rounds_value, bool)
            and max_rounds_value >= 1
            else DEFAULT_MAX_TOOL_ROUNDS
        )
        speak_value = values.get("speak_responses", True)
        return cls(
            provider=_string_value(values.get("provider")),
            model=_string_value(values.get("model")),
            api_key=_string_value(values.get("api_key")),
            base_url=_string_value(values.get("base_url")),
            system_prompt=_string_value(
                values.get("system_prompt"), default=DEFAULT_SYSTEM_PROMPT
            ),
            max_tool_rounds=max_rounds,
            speak_responses=speak_value if isinstance(speak_value, bool) else True,
        )


def _string_value(value: Any, *, default: str = "") -> str:
    if isinstance(value, str):
        return value
    return default
