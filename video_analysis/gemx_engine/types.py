"""Small immutable values shared by the GEM-X integration layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class GemXLandmark:
    """One 2D GEM-X landmark in pixel and normalized coordinates."""

    x: float
    y: float
    normalized_x: float
    normalized_y: float
    confidence: float
    z: Optional[float] = None

    def as_pixel_dict(self) -> dict[str, float]:
        value = {"x": self.x, "y": self.y, "vis": self.confidence}
        if self.z is not None:
            value["z"] = self.z
        return value

    def as_normalized_dict(self) -> dict[str, float]:
        return {
            "x": self.normalized_x,
            "y": self.normalized_y,
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class GemXFramePose:
    """Canonical and whole-body landmarks produced for one source frame."""

    canonical: Mapping[str, GemXLandmark] = field(default_factory=dict)
    whole_body: Mapping[int, GemXLandmark] = field(default_factory=dict)
    track_id: Optional[int] = None
    inference_ms: float = 0.0
    provider: str = ""
    detected: bool = False

    def as_legacy_keypoints(self) -> dict[str, dict[str, float]]:
        return {name: landmark.as_pixel_dict() for name, landmark in self.canonical.items()}


@dataclass(frozen=True)
class GemX3DMotion:
    """Paths and metadata returned by the full temporal GEM-X pipeline."""

    frame_count: int
    output_dir: str
    pose_path: Optional[str] = None
    in_camera_video: Optional[str] = None
    global_video: Optional[str] = None
    payload: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GemXHealth:
    """Observable readiness state of the local GEM-X runtime."""

    ready: bool
    provider: str
    models_ready: bool
    last_error: Optional[str]
    model_version: str
