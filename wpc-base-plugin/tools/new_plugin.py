from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

from plugin_contract import validate_plugin_dir

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "template" / "plugin-template"
PLUGIN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

NAME_TOKEN = "__PLUGIN_NAME__"
DESCRIPTION_TOKEN = "__PLUGIN_DESCRIPTION__"
DEFAULT_DESCRIPTION = "Плагин wirepod continuation"

TEXT_SUFFIXES = {
    ".py",
    ".json",
    ".md",
    ".txt",
    ".toml",
    ".cfg",
    ".ini",
    ".yaml",
    ".yml",
    ".js",
    ".ts",
    ".svelte",
    ".conf",
    ".html",
}
IGNORED_NAMES = (
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
)


class ScaffoldError(Exception):
    pass


def scaffold_plugin(
    name: str,
    target_parent: Path,
    *,
    description: str = DEFAULT_DESCRIPTION,
    template_dir: Path = TEMPLATE_DIR,
) -> Path:
    if not PLUGIN_NAME_RE.match(name):
        raise ScaffoldError(
            f"invalid plugin name {name!r}: use lowercase letters, digits, '-' or '_'"
        )
    if not template_dir.is_dir():
        raise ScaffoldError(f"template directory not found: {template_dir}")
    target = target_parent / name
    if target.exists():
        raise ScaffoldError(f"target already exists: {target}")
    target_parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(template_dir, target, ignore=shutil.ignore_patterns(*IGNORED_NAMES))
    _replace_tokens(target, {NAME_TOKEN: name, DESCRIPTION_TOKEN: description})
    errors = validate_plugin_dir(target)
    if errors:
        shutil.rmtree(target, ignore_errors=True)
        raise ScaffoldError("generated plugin failed contract validation: " + "; ".join(errors))
    return target


def _replace_tokens(root: Path, replacements: dict[str, str]) -> None:
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8")
        updated = text
        for token, value in replacements.items():
            updated = updated.replace(token, value)
        if updated != text:
            path.write_text(updated, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a new wirepod plugin from the base library template."
    )
    parser.add_argument("name", help="plugin directory name, e.g. wirepod-my-plugin")
    parser.add_argument(
        "--target",
        type=Path,
        default=Path.cwd(),
        help="parent directory for the new plugin (default: current directory)",
    )
    parser.add_argument("--description", default=DEFAULT_DESCRIPTION)
    args = parser.parse_args(argv)
    try:
        created = scaffold_plugin(args.name, args.target, description=args.description)
    except ScaffoldError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"created {created}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
