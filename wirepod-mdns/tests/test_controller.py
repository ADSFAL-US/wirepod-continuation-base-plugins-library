from __future__ import annotations

import importlib.util
from pathlib import Path

_CONTROLLER_PATH = Path(__file__).resolve().parents[1] / "app" / "controller.py"
_SPEC = importlib.util.spec_from_file_location("mdns_controller", _CONTROLLER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
controller = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(controller)


def test_normalize_ssh_domain_accepts_local_domain() -> None:
    assert controller.normalize_ssh_domain("Vector-Server.local.", "wirepod.local") == "vector-server.local"


def test_normalize_ssh_domain_rejects_invalid_and_conflicting() -> None:
    assert controller.normalize_ssh_domain("", "wirepod.local") is None
    assert controller.normalize_ssh_domain("  ", "wirepod.local") is None
    assert controller.normalize_ssh_domain("example.com", "wirepod.local") is None
    assert controller.normalize_ssh_domain("wirepod.local", "wirepod.local") is None
    assert controller.normalize_ssh_domain("escapepod.local", "wirepod.local") is None


def test_resolve_domains_returns_panel_and_ssh_domains() -> None:
    panel, ssh = controller.resolve_domains(
        {"panel_domain": "panel.local", "ssh_domain": "vector-server.local"}
    )
    assert (panel, ssh) == ("panel.local", "vector-server.local")


def test_resolve_domains_drops_ssh_when_conflicts_with_default_panel() -> None:
    panel, ssh = controller.resolve_domains(
        {"panel_domain": "not a domain", "ssh_domain": "wirepod.local"}
    )
    assert panel == "wirepod.local"
    assert ssh is None
