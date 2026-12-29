from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderConfig:
    plugin_name: str
    provider_id: str
    display_name: str
    default_base_url: str | None
    requires_api_key: bool
    supports_base_url: bool = True
    model_catalog: tuple[tuple[str, str], ...] = ()


PROVIDER = ProviderConfig(
    plugin_name="wirepod-openrouter-provider",
    provider_id="openrouter",
    display_name="OpenRouter",
    default_base_url="https://openrouter.ai/api/v1",
    requires_api_key=True,
)
