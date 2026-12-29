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
    plugin_name="wirepod-deepseek-provider",
    provider_id="deepseek",
    display_name="DeepSeek",
    default_base_url="https://api.deepseek.com/v1",
    requires_api_key=True,
    model_catalog=(
        ("deepseek-flash", "DeepSeek V4.1 Flash"),
        ("deepseek-v4-flash", "DeepSeek V4 Flash"),
        ("deepseek-v4-flash-vision-exp", "DeepSeek V4 Flash Vision Exp"),
        ("deepseek-v4-pro", "DeepSeek V4 Pro"),
    ),
)
