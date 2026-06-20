"""Observable NVIDIA GEM-X runtime health."""

from fastapi import APIRouter

from video_analysis.gemx_engine.factory import get_gemx_pose_backend

router = APIRouter(tags=["engine"])


@router.get("/health")
async def engine_health() -> dict:
    """Return model readiness without forcing a heavyweight model load."""

    health = get_gemx_pose_backend().health()
    return {
        "engine": "nvidia-gem-x",
        "ready": health.ready,
        "provider": health.provider,
        "models_ready": health.models_ready,
        "last_error": health.last_error,
        "model_version": health.model_version,
    }
