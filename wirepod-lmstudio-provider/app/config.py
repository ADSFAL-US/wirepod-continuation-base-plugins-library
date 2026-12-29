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
    plugin_name="wirepod-lmstudio-provider",
    provider_id="lmstudio",
    display_name="LM Studio",
    default_base_url=None,
    requires_api_key=False,
)
