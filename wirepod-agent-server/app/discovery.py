from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import AgentError


@dataclass(frozen=True)
class PluginMethod:
    id: str
    http_method: str
    path: str


@dataclass(frozen=True)
class PluginDescriptor:
    name: str
    methods: dict[str, PluginMethod]

    def method(self, method_id: str) -> PluginMethod | None:
        return self.methods.get(method_id)


def parse_plugins(payload: Any) -> list[PluginDescriptor]:
    if not isinstance(payload, list):
        raise AgentError(502, "core returned an unexpected plugin list", "core_error")
    descriptors: list[PluginDescriptor] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str):
            continue
        if item.get("status", "running") != "running":
            continue
        methods: dict[str, PluginMethod] = {}
        for raw in item.get("methods", []) or []:
            if not isinstance(raw, dict):
                continue
            method_id = raw.get("id")
            path = raw.get("path")
            if not isinstance(method_id, str) or not isinstance(path, str):
                continue
            http_method = raw.get("http_method")
            if not isinstance(http_method, str):
                http_method = "GET"
            methods[method_id] = PluginMethod(method_id, http_method, path)
        descriptors.append(PluginDescriptor(name=name, methods=methods))
    return descriptors
