from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_CORE_URL = "http://core:8000"
DEFAULT_NETWORK = "wirepod"


@dataclass(frozen=True)
class PluginEnvironment:
    core_url: str = DEFAULT_CORE_URL
    plugin_name: str = ""
    network: str = DEFAULT_NETWORK

    @classmethod
    def from_env(cls) -> PluginEnvironment:
        return cls(
            core_url=os.environ.get("WIREPOD_CORE_URL", DEFAULT_CORE_URL).rstrip("/"),
            plugin_name=os.environ.get("WIREPOD_PLUGIN_NAME", ""),
            network=os.environ.get("WIREPOD_NETWORK", DEFAULT_NETWORK),
        )
