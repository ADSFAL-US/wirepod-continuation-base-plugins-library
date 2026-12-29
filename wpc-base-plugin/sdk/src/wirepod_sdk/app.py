from __future__ import annotations

from fastapi import FastAPI


def create_plugin_app(
    name: str,
    *,
    title: str | None = None,
    version: str = "0.1.0",
) -> FastAPI:
    if not name:
        raise ValueError("plugin name is required")
    app = FastAPI(title=title or name, version=version)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "plugin": name}

    return app
