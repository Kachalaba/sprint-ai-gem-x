"""Stable SPRINT-facing API for NVIDIA GEM-X inference."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Protocol

import numpy as np

from .keypoints import soma77_to_canonical
from .types import GemX3DMotion, GemXFramePose, GemXHealth
from .vendor import OfficialGemXRuntime, VendorVideoResult


class GemXRuntime(Protocol):
    provider: str
    models_ready: bool
    model_version: str

    def infer_frame(
        self, frame: np.ndarray, track_id: Optional[int] = None
    ) -> tuple[np.ndarray, int]: ...

    def infer_video(self, video_path: Path, output_dir: Path) -> VendorVideoResult: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class GemXVideoAnalysis:
    frames: tuple[GemXFramePose, ...]
    motion: GemX3DMotion


class GemXPoseBackend:
    """Lazy, observable and thread-safe owner of the official runtime."""

    def __init__(
        self,
        runtime_factory: Callable[[], GemXRuntime] = OfficialGemXRuntime,
        confidence_threshold: float = 0.3,
    ) -> None:
        self._runtime_factory = runtime_factory
        self._confidence_threshold = confidence_threshold
        self._runtime: Optional[GemXRuntime] = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self._last_error: Optional[str] = None

    def _get_runtime(self) -> GemXRuntime:
        if self._runtime is None:
            with self._load_lock:
                if self._runtime is None:
                    self._runtime = self._runtime_factory()
        return self._runtime

    def process_frame(
        self, frame: np.ndarray, track_id: Optional[int] = None
    ) -> GemXFramePose:
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
            raise ValueError("GEM-X expects a BGR frame shaped (height, width, 3)")
        started = time.perf_counter()
        try:
            runtime = self._get_runtime()
            with self._inference_lock:
                points, resolved_track_id = runtime.infer_frame(frame, track_id=track_id)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            pose = soma77_to_canonical(
                points,
                width=frame.shape[1],
                height=frame.shape[0],
                threshold=self._confidence_threshold,
                track_id=resolved_track_id,
                inference_ms=elapsed_ms,
                provider=runtime.provider,
            )
            self._last_error = None
            return pose
        except Exception as exc:
            self._last_error = str(exc)
            raise

    def process_video(self, video_path: Path, output_dir: Path) -> GemXVideoAnalysis:
        try:
            runtime = self._get_runtime()
            # Full temporal GEM-X runs in its own vendor subprocess. Keeping it
            # behind the frame-inference lock would freeze the live overlay for
            # the entire 3D window, so only in-process frame inference is locked.
            result = runtime.infer_video(Path(video_path), Path(output_dir))
            frames = tuple(
                soma77_to_canonical(
                    frame,
                    width=result.width,
                    height=result.height,
                    threshold=self._confidence_threshold,
                    provider=runtime.provider,
                )
                for frame in result.keypoints
            )
            self._last_error = None
            return GemXVideoAnalysis(
                frames=frames,
                motion=GemX3DMotion(
                    frame_count=len(frames),
                    output_dir=str(result.output_dir),
                    pose_path=str(result.pose_path) if result.pose_path else None,
                    in_camera_video=(
                        str(result.in_camera_video) if result.in_camera_video else None
                    ),
                    global_video=str(result.global_video) if result.global_video else None,
                ),
            )
        except Exception as exc:
            self._last_error = str(exc)
            raise

    def health(self) -> GemXHealth:
        runtime = self._runtime
        if runtime is None:
            return GemXHealth(
                ready=False,
                provider="unloaded",
                models_ready=False,
                last_error=self._last_error,
                model_version="unloaded",
            )
        return GemXHealth(
            ready=self._last_error is None and runtime.models_ready,
            provider=runtime.provider,
            models_ready=runtime.models_ready,
            last_error=self._last_error,
            model_version=runtime.model_version,
        )

    def close(self) -> None:
        with self._load_lock:
            runtime = self._runtime
            self._runtime = None
        if runtime is not None:
            runtime.close()
