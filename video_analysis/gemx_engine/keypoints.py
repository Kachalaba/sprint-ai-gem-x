"""Convert NVIDIA SOMA/VitPose 77-point output to SPRINT landmarks."""

from __future__ import annotations

from typing import Mapping, Optional

import numpy as np

from .types import GemXFramePose, GemXLandmark

# NVIDIA's SOMA77 hierarchy uses indices 11-38 for the left arm/hand,
# 39-66 for the right arm/hand, and 67-76 for both legs. The stable body
# joints below are the subset consumed by SPRINT's sport analyzers.
SOMA77_CANONICAL_INDICES: Mapping[int, str] = {
    8: "nose",
    9: "left_eye",
    10: "right_eye",
    12: "left_shoulder",
    13: "left_elbow",
    14: "left_wrist",
    40: "right_shoulder",
    41: "right_elbow",
    42: "right_wrist",
    67: "left_hip",
    68: "left_knee",
    69: "left_ankle",
    70: "left_heel",
    71: "left_foot_index",
    72: "right_hip",
    73: "right_knee",
    74: "right_ankle",
    75: "right_heel",
    76: "right_foot_index",
}


def soma77_to_canonical(
    points: np.ndarray,
    *,
    width: int,
    height: int,
    threshold: float = 0.3,
    track_id: Optional[int] = None,
    inference_ms: float = 0.0,
    provider: str = "",
) -> GemXFramePose:
    """Map a ``(77, 3)`` ``x, y, confidence`` array into SPRINT values."""

    array = np.asarray(points)
    if array.shape != (77, 3):
        raise ValueError(f"Expected SOMA keypoints with shape (77, 3), got {array.shape}")
    if width <= 0 or height <= 0:
        raise ValueError("Frame width and height must be positive")
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("Confidence threshold must be between 0 and 1")

    whole_body: dict[int, GemXLandmark] = {}
    canonical: dict[str, GemXLandmark] = {}
    for index, (x, y, confidence) in enumerate(array):
        confidence_value = float(confidence)
        if not np.isfinite((x, y, confidence)).all() or confidence_value < threshold:
            continue
        landmark = GemXLandmark(
            x=float(x),
            y=float(y),
            normalized_x=float(x) / float(width),
            normalized_y=float(y) / float(height),
            confidence=confidence_value,
        )
        whole_body[index] = landmark
        name = SOMA77_CANONICAL_INDICES.get(index)
        if name is not None:
            canonical[name] = landmark

    for source, alias in (
        ("left_foot_index", "left_toe"),
        ("right_foot_index", "right_toe"),
    ):
        if source in canonical:
            canonical[alias] = canonical[source]

    return GemXFramePose(
        canonical=canonical,
        whole_body=whole_body,
        track_id=track_id,
        inference_ms=float(inference_ms),
        provider=provider,
        detected=bool(canonical),
    )
