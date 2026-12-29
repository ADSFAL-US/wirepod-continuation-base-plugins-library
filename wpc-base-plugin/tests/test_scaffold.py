from __future__ import annotations

from pathlib import Path

import pytest
from new_plugin import (
    DESCRIPTION_TOKEN,
    NAME_TOKEN,
    ScaffoldError,
    main,
    scaffold_plugin,
)
from plugin_contract import validate_plugin_dir


def test_scaffold_creates_valid_plugin(tmp_path: Path) -> None:
    target = scaffold_plugin(
        "wirepod-demo", tmp_path / "plugins", description="Демо-плагин"
    )

    assert target == tmp_path / "plugins" / "wirepod-demo"
    assert validate_plugin_dir(target) == []
    assert (target / "Dockerfile").is_file()
    assert (target / "app" / "main.py").is_file()
    assert (target / "tests" / "test_app.py").is_file()

    main_py = (target / "app" / "main.py").read_text(encoding="utf-8")
    assert 'PLUGIN_NAME = "wirepod-demo"' in main_py
    assert 'DESCRIPTION = "Демо-плагин"' in main_py

    readme = (target / "README.md").read_text(encoding="utf-8")
    assert "# wirepod-demo" in readme
    assert "Демо-плагин" in readme


def test_scaffold_replaces_all_placeholders(tmp_path: Path) -> None:
    target = scaffold_plugin("wirepod-demo", tmp_path)

    for path in target.rglob("*"):
        if path.is_file() and path.suffix in {".py", ".md", ".json"}:
            text = path.read_text(encoding="utf-8")
            assert NAME_TOKEN not in text, path
            assert DESCRIPTION_TOKEN not in text, path


@pytest.mark.parametrize("name", ["Bad Name", "../escape", "-dash", "UPPER", ""])
def test_scaffold_rejects_invalid_name(tmp_path: Path, name: str) -> None:
    with pytest.raises(ScaffoldError, match="invalid plugin name"):
        scaffold_plugin(name, tmp_path)


def test_scaffold_rejects_existing_target(tmp_path: Path) -> None:
    (tmp_path / "wirepod-demo").mkdir()

    with pytest.raises(ScaffoldError, match="already exists"):
        scaffold_plugin("wirepod-demo", tmp_path)


def test_scaffold_rejects_missing_template(tmp_path: Path) -> None:
    with pytest.raises(ScaffoldError, match="template directory not found"):
        scaffold_plugin("wirepod-demo", tmp_path, template_dir=tmp_path / "nope")


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["wirepod-cli", "--target", str(tmp_path)]) == 0
    assert (tmp_path / "wirepod-cli" / "methods.json").is_file()
    assert "created" in capsys.readouterr().out

    assert main(["Bad Name", "--target", str(tmp_path)]) == 1
    assert "error:" in capsys.readouterr().err
