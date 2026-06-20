from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import engine  # noqa: E402


def test_engine_health_exposes_gemx_provider_and_readiness(monkeypatch) -> None:
    backend = SimpleNamespace(
        health=lambda: SimpleNamespace(
            ready=True,
            provider="CoreMLExecutionProvider",
            models_ready=True,
            last_error=None,
            model_version="3299255",
        )
    )
    monkeypatch.setattr(engine, "get_gemx_pose_backend", lambda: backend)
    app = FastAPI()
    app.include_router(engine.router, prefix="/api/engine")

    response = TestClient(app).get("/api/engine/health")

    assert response.status_code == 200
    assert response.json() == {
        "engine": "nvidia-gem-x",
        "ready": True,
        "provider": "CoreMLExecutionProvider",
        "models_ready": True,
        "last_error": None,
        "model_version": "3299255",
    }
