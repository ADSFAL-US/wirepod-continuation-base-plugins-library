from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

PLUGIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
METHOD_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")
OPTION_KEY_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*$")

HTTP_METHODS = frozenset({"GET", "POST", "PUT", "DELETE", "PATCH"})
OPTION_TYPES = frozenset({"string", "number", "boolean", "select"})


def validate_plugin_dir(plugin_dir: Path) -> list[str]:
    """Validate a plugin directory against the wirepod plugin contract.

    Returns a list of human-readable errors; an empty list means the plugin is valid.
    """
    errors: list[str] = []
    if not plugin_dir.is_dir():
        return [f"{plugin_dir}: plugin directory does not exist"]
    if not PLUGIN_NAME_RE.match(plugin_dir.name):
        errors.append(
            f"invalid plugin directory name {plugin_dir.name!r}: "
            "use lowercase letters, digits, '-' or '_'"
        )
    if not (plugin_dir / "Dockerfile").is_file():
        errors.append("missing Dockerfile")

    methods = _load_json(plugin_dir / "methods.json", required=True, errors=errors)
    if methods is not None:
        _validate_methods(methods, errors)

    options = _load_json(plugin_dir / "options.json", required=False, errors=errors)
    if options is not None:
        _validate_options(options, errors)

    for filename in ("dependencies.json", "recommends.json"):
        data = _load_json(plugin_dir / filename, required=False, errors=errors)
        if data is not None:
            _validate_name_list(data, filename, errors)

    resources = _load_json(plugin_dir / "resources.json", required=False, errors=errors)
    if resources is not None:
        _validate_resources(resources, errors)

    return errors


def _load_json(path: Path, *, required: bool, errors: list[str]) -> Any | None:
    if not path.is_file():
        if required:
            errors.append(f"missing {path.name}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{path.name}: {exc}")
        return None


def _validate_methods(data: Any, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("methods.json: expected JSON object")
        return

    pinned = data.get("pinned", False)
    if not isinstance(pinned, bool):
        errors.append("methods.json: 'pinned' must be a boolean")

    methods = data.get("methods", [])
    if not isinstance(methods, list):
        errors.append("methods.json: 'methods' must be a list")
    else:
        _validate_method_list(methods, errors)

    ports = data.get("ports", [])
    if not isinstance(ports, list):
        errors.append("methods.json: 'ports' must be a list")
    else:
        _validate_ports(ports, errors)


def _validate_method_list(methods: list[Any], errors: list[str]) -> None:
    seen: set[str] = set()
    for index, item in enumerate(methods):
        where = f"methods.json: methods[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: expected object")
            continue
        method_id = item.get("id")
        if not isinstance(method_id, str) or not METHOD_ID_RE.match(method_id):
            errors.append(f"{where}: invalid or missing 'id'")
        elif method_id in seen:
            errors.append(f"{where}: duplicate id {method_id!r}")
        else:
            seen.add(method_id)

        http_method = item.get("http_method", "GET")
        if not isinstance(http_method, str) or http_method not in HTTP_METHODS:
            errors.append(f"{where}: invalid http_method {http_method!r}")
        path = item.get("path")
        if not isinstance(path, str) or not path.startswith("/"):
            errors.append(f"{where}: 'path' must start with '/'")
        description = item.get("description", "")
        if not isinstance(description, str):
            errors.append(f"{where}: 'description' must be a string")


def _validate_ports(ports: list[Any], errors: list[str]) -> None:
    for index, port in enumerate(ports):
        where = f"methods.json: ports[{index}]"
        if not isinstance(port, dict):
            errors.append(f"{where}: expected object")
            continue
        for key in ("container", "host"):
            value = port.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
                errors.append(f"{where}: '{key}' must be an integer in 1..65535")


def _validate_options(data: Any, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("options.json: expected JSON object")
        return
    options = data.get("options", [])
    if not isinstance(options, list):
        errors.append("options.json: 'options' must be a list")
        return
    seen: set[str] = set()
    visible_refs: list[tuple[str, str]] = []
    for index, item in enumerate(options):
        where = f"options.json: options[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: expected object")
            continue
        key = item.get("key")
        if not isinstance(key, str) or not OPTION_KEY_RE.match(key):
            errors.append(f"{where}: invalid or missing 'key'")
        elif key in seen:
            errors.append(f"{where}: duplicate key {key!r}")
        else:
            seen.add(key)
        label = item.get("label")
        if not isinstance(label, str) or not label:
            errors.append(f"{where}: 'label' is required")
        option_type = item.get("type")
        if not isinstance(option_type, str) or option_type not in OPTION_TYPES:
            errors.append(f"{where}: invalid type {option_type!r}")
            continue
        choices = item.get("choices", [])
        if not isinstance(choices, list) or not all(isinstance(choice, str) for choice in choices):
            errors.append(f"{where}: 'choices' must be a list of strings")
            choices = []
        choices_source = item.get("choices_source")
        has_source = choices_source is not None
        if has_source:
            source_method = (
                choices_source.get("method") if isinstance(choices_source, dict) else None
            )
            if not isinstance(source_method, str) or not METHOD_ID_RE.match(source_method):
                errors.append(f"{where}: invalid 'choices_source.method'")
        if option_type == "select" and not choices and not has_source:
            errors.append(f"{where}: select option requires 'choices' or 'choices_source'")
        if has_source and option_type != "select":
            errors.append(f"{where}: 'choices_source' is only supported for select options")
        if has_source and choices:
            errors.append(f"{where}: use either 'choices' or 'choices_source', not both")
        if "default" in item and item["default"] is not None:
            dynamic_select = option_type == "select" and has_source
            if not _matches_type(option_type, item["default"], choices, dynamic_select):
                errors.append(f"{where}: invalid default value {item['default']!r}")
        description = item.get("description", "")
        if not isinstance(description, str):
            errors.append(f"{where}: 'description' must be a string")
        secret = item.get("secret", False)
        if not isinstance(secret, bool):
            errors.append(f"{where}: 'secret' must be a boolean")
        searchable = item.get("searchable", False)
        if not isinstance(searchable, bool):
            errors.append(f"{where}: 'searchable' must be a boolean")
        visible_if = item.get("visible_if")
        if visible_if is not None:
            if not isinstance(visible_if, dict):
                errors.append(f"{where}: 'visible_if' must be an object")
            else:
                referenced = visible_if.get("option")
                if not isinstance(referenced, str) or not OPTION_KEY_RE.match(referenced):
                    errors.append(f"{where}: invalid 'visible_if.option'")
                else:
                    visible_refs.append((where, referenced))
                meta = visible_if.get("meta")
                if meta is not None and not isinstance(meta, str):
                    errors.append(f"{where}: 'visible_if.meta' must be a string")
    for where, referenced in visible_refs:
        if referenced not in seen:
            errors.append(f"{where}: visible_if references unknown option {referenced!r}")


def _matches_type(
    option_type: str, value: Any, choices: list[str], dynamic_select: bool = False
) -> bool:
    if option_type == "string":
        return isinstance(value, str)
    if option_type == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if option_type == "boolean":
        return isinstance(value, bool)
    if option_type == "select":
        if not isinstance(value, str):
            return False
        return True if dynamic_select else value in choices
    return False


def _validate_resources(data: Any, errors: list[str]) -> None:
    if not isinstance(data, dict):
        errors.append("resources.json: expected JSON object")
        return
    sections = {
        "runtime": ("memory_mb", "disk_mb", "network_mb"),
        "build": ("memory_mb", "disk_mb", "network_mb", "layers"),
    }
    allowed_sections = set(sections)
    for section in data:
        if section not in allowed_sections:
            errors.append(f"resources.json: unknown section {section!r}")
    for section, fields in sections.items():
        if section not in data:
            continue
        payload = data[section]
        where = f"resources.json: {section}"
        if not isinstance(payload, dict):
            errors.append(f"{where}: expected object")
            continue
        for key in payload:
            if key not in fields:
                errors.append(f"{where}: unknown field {key!r}")
        for field_name in fields:
            if field_name not in payload:
                continue
            value = payload[field_name]
            if field_name == "layers":
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    errors.append(f"{where}: 'layers' must be a non-negative integer")
            elif (
                not isinstance(value, int | float)
                or isinstance(value, bool)
                or value < 0
            ):
                errors.append(f"{where}: '{field_name}' must be a non-negative number")


def _validate_name_list(data: Any, filename: str, errors: list[str]) -> None:
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        errors.append(f"{filename}: expected JSON array of plugin names")
        return
    for item in data:
        if not PLUGIN_NAME_RE.match(item):
            errors.append(f"{filename}: invalid plugin name {item!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate wirepod plugin directories against the plugin contract."
    )
    parser.add_argument("plugin_dirs", nargs="+", type=Path)
    args = parser.parse_args(argv)
    failed = False
    for plugin_dir in args.plugin_dirs:
        errors = validate_plugin_dir(plugin_dir)
        if errors:
            failed = True
            print(f"[FAIL] {plugin_dir}")
            for error in errors:
                print(f"  - {error}")
        else:
            print(f"[OK] {plugin_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
