from __future__ import annotations

import json
from pathlib import Path

import pytest
from plugin_contract import main, validate_plugin_dir

LIBRARY_ROOT = Path(__file__).resolve().parent.parent
SIBLING_PLUGIN_DIR = LIBRARY_ROOT.parent / "wirepod-wui"
TEMPLATE_DIR = LIBRARY_ROOT / "template" / "plugin-template"


def make_plugin(root: Path, name: str = "demo") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    (directory / "methods.json").write_text(
        json.dumps(
            {
                "methods": [
                    {
                        "id": "health",
                        "http_method": "GET",
                        "path": "/health",
                        "description": "ok",
                    }
                ],
                "ports": [{"container": 443, "host": 443}],
            }
        ),
        encoding="utf-8",
    )
    (directory / "options.json").write_text(
        json.dumps(
            {
                "options": [
                    {"key": "name", "label": "Name", "type": "string", "default": "x"},
                    {
                        "key": "mode",
                        "label": "Mode",
                        "type": "select",
                        "choices": ["a", "b"],
                        "default": "a",
                    },
                    {"key": "retries", "label": "Retries", "type": "number", "default": 3},
                    {"key": "enabled", "label": "Enabled", "type": "boolean", "default": True},
                ]
            }
        ),
        encoding="utf-8",
    )
    (directory / "dependencies.json").write_text('["other"]', encoding="utf-8")
    (directory / "recommends.json").write_text('["nice"]', encoding="utf-8")
    return directory


def write_json(directory: Path, filename: str, data: object) -> None:
    (directory / filename).write_text(json.dumps(data), encoding="utf-8")


def test_valid_plugin_passes(tmp_path: Path) -> None:
    assert validate_plugin_dir(make_plugin(tmp_path)) == []


def test_template_passes() -> None:
    assert validate_plugin_dir(TEMPLATE_DIR) == []


def test_wirepod_wui_passes() -> None:
    if not SIBLING_PLUGIN_DIR.is_dir():
        pytest.skip("wirepod-wui is not present in this checkout")
    assert validate_plugin_dir(SIBLING_PLUGIN_DIR) == []


def test_missing_directory_reports_error(tmp_path: Path) -> None:
    errors = validate_plugin_dir(tmp_path / "ghost")

    assert errors
    assert "does not exist" in errors[0]


def test_missing_dockerfile_is_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    (directory / "Dockerfile").unlink()

    assert "missing Dockerfile" in validate_plugin_dir(directory)


def test_missing_methods_manifest_is_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    (directory / "methods.json").unlink()

    assert "missing methods.json" in validate_plugin_dir(directory)


def test_invalid_directory_name_is_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path, name="Bad Name")

    errors = validate_plugin_dir(directory)

    assert any("invalid plugin directory name" in error for error in errors)


def test_invalid_json_is_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    (directory / "methods.json").write_text("{broken", encoding="utf-8")

    errors = validate_plugin_dir(directory)

    assert any("methods.json" in error for error in errors)


def test_duplicate_method_ids_are_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "methods.json",
        {
            "methods": [
                {"id": "ping", "path": "/a"},
                {"id": "ping", "path": "/b"},
            ]
        },
    )

    errors = validate_plugin_dir(directory)

    assert any("duplicate id" in error for error in errors)


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ({"id": "ping", "http_method": "FETCH", "path": "/ping"}, "http_method"),
        ({"id": "ping", "path": "ping"}, "path"),
        ({"id": "1bad", "path": "/ping"}, "id"),
    ],
)
def test_invalid_method_entries_are_reported(
    tmp_path: Path, method: dict[str, object], expected: str
) -> None:
    directory = make_plugin(tmp_path)
    write_json(directory, "methods.json", {"methods": [method]})

    errors = validate_plugin_dir(directory)

    assert any(expected in error for error in errors)


def test_invalid_ports_and_pinned_are_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "methods.json",
        {"methods": [], "ports": [{"container": 0, "host": 70000}], "pinned": "yes"},
    )

    errors = validate_plugin_dir(directory)

    assert any("pinned" in error for error in errors)
    assert sum("must be an integer" in error for error in errors) == 2


def test_select_option_requires_choices(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "options.json",
        {"options": [{"key": "mode", "label": "Mode", "type": "select"}]},
    )

    errors = validate_plugin_dir(directory)

    assert any("choices" in error for error in errors)


@pytest.mark.parametrize(
    ("option_type", "default"),
    [
        ("string", 42),
        ("number", "ten"),
        ("number", True),
        ("boolean", 1),
        ("select", "missing"),
    ],
)
def test_invalid_option_defaults_are_reported(
    tmp_path: Path, option_type: str, default: object
) -> None:
    directory = make_plugin(tmp_path)
    option: dict[str, object] = {
        "key": "value",
        "label": "Value",
        "type": option_type,
        "default": default,
    }
    if option_type == "select":
        option["choices"] = ["a", "b"]
    write_json(directory, "options.json", {"options": [option]})

    errors = validate_plugin_dir(directory)

    assert any("invalid default" in error for error in errors)


def test_duplicate_option_keys_are_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    option = {"key": "value", "label": "Value", "type": "string"}
    write_json(directory, "options.json", {"options": [option, option]})

    errors = validate_plugin_dir(directory)

    assert any("duplicate key" in error for error in errors)


@pytest.mark.parametrize("filename", ["dependencies.json", "recommends.json"])
def test_dependency_lists_must_be_arrays_of_names(tmp_path: Path, filename: str) -> None:
    directory = make_plugin(tmp_path)
    write_json(directory, filename, {"plugins": []})
    assert any("expected JSON array" in error for error in validate_plugin_dir(directory))

    write_json(directory, filename, ["valid-name", "Bad Name"])
    assert any("invalid plugin name" in error for error in validate_plugin_dir(directory))


def test_resources_manifest_is_validated(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "resources.json",
        {
            "runtime": {"memory_mb": 128, "disk_mb": 256, "network_mb": 16},
            "build": {
                "memory_mb": 512,
                "disk_mb": 1024,
                "network_mb": 64,
                "layers": 6,
            },
        },
    )
    assert validate_plugin_dir(directory) == []

    write_json(directory, "resources.json", {"runtime": {"memory_mb": -1}})
    errors = validate_plugin_dir(directory)
    assert any("memory_mb" in error and "non-negative" in error for error in errors)

    write_json(directory, "resources.json", {"build": {"layers": True}})
    errors = validate_plugin_dir(directory)
    assert any("layers" in error and "integer" in error for error in errors)

    write_json(directory, "resources.json", {"unknown": {}})
    assert any("unknown section" in error for error in validate_plugin_dir(directory))


def test_dynamic_select_and_visibility_are_valid(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "options.json",
        {
            "options": [
                {
                    "key": "provider",
                    "label": "Provider",
                    "type": "select",
                    "default": "",
                    "choices_source": {"method": "option_providers"},
                },
                {
                    "key": "model",
                    "label": "Model",
                    "type": "select",
                    "searchable": True,
                    "default": "",
                    "choices_source": {"method": "option_models"},
                },
                {
                    "key": "api_key",
                    "label": "API key",
                    "type": "string",
                    "visible_if": {
                        "option": "provider",
                        "meta": "requires_api_key",
                        "equals": True,
                    },
                },
            ]
        },
    )

    assert validate_plugin_dir(directory) == []


def test_dynamic_option_errors_are_reported(tmp_path: Path) -> None:
    directory = make_plugin(tmp_path)
    write_json(
        directory,
        "options.json",
        {
            "options": [
                {
                    "key": "provider",
                    "label": "Provider",
                    "type": "select",
                    "choices_source": {"method": "bad method"},
                },
                {
                    "key": "text",
                    "label": "Text",
                    "type": "string",
                    "choices_source": {"method": "source"},
                },
                {
                    "key": "value",
                    "label": "Value",
                    "type": "string",
                    "visible_if": {"option": "ghost", "meta": "flag", "equals": True},
                },
            ]
        },
    )

    errors = validate_plugin_dir(directory)

    assert any("choices_source.method" in error for error in errors)
    assert any("only supported for select" in error for error in errors)
    assert any("unknown option" in error for error in errors)


def test_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    valid = make_plugin(tmp_path, name="valid")
    invalid = make_plugin(tmp_path, name="also-valid")
    (invalid / "Dockerfile").unlink()

    assert main([str(valid)]) == 0
    assert "[OK]" in capsys.readouterr().out

    assert main([str(valid), str(invalid)]) == 1
    output = capsys.readouterr().out
    assert "[FAIL]" in output
    assert "missing Dockerfile" in output
