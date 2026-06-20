"""Process-wide cache for the heavy local GEM-X model runtime."""

from __future__ import annotations

from functools import lru_cache

from .backend import GemXPoseBackend


@lru_cache(maxsize=1)
def get_gemx_pose_backend() -> GemXPoseBackend:
    """Return the shared GEM-X/CoreML backend used by product services."""

    return GemXPoseBackend()
