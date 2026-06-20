"""Shared full-video GEM-X contract for all uploaded sport workflows."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from .backend import GemXPoseBackend
from .factory import get_gemx_pose_backend


@dataclass(frozen=True)
class UploadedGemXResult:
    keypoint_frames: tuple[dict[str, tuple[float, float]], ...]
    engine: Mapping[str, Any]
    motion_3d: Mapping[str, Any]


def analyze_uploaded_video(
    video_path: Path,
    output_dir: Path,
    *,
    backend: Optional[GemXPoseBackend] = None,
) -> UploadedGemXResult:
    """Run full NVIDIA temporal inference once and normalize its product payload."""

    active_backend = backend or get_gemx_pose_backend()
    analysis = active_backend.process_video(Path(video_path), Path(output_dir))
    frames = tuple(
        {
            name: (landmark.x, landmark.y)
            for name, landmark in frame.canonical.items()
        }
        for frame in analysis.frames
    )
    provider = analysis.frames[0].provider if analysis.frames else active_backend.health().provider
    return UploadedGemXResult(
        keypoint_frames=frames,
        engine={
            "name": "nvidia-gem-x",
            "provider": provider,
            "whole_body_joints": 77,
            "temporal_3d": True,
        },
        motion_3d=asdict(analysis.motion),
    )
