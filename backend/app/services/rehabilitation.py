"""Stateful live and uploaded-video rehabilitation processing."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Optional

import cv2
import numpy as np

from video_analysis.biomechanics_visualizer import BiomechanicsVisualizer
from video_analysis.frame_extractor import extract_frames_from_video
from video_analysis.gemx_engine.factory import get_gemx_pose_backend
from video_analysis.gemx_engine.live import GemXLiveEngine, GemXTemporalWindowProcessor
from video_analysis.gemx_engine.types import GemXFramePose, GemXLandmark
from video_analysis.gemx_engine.video import UploadedGemXResult, analyze_uploaded_video
from video_analysis.rehab_analyzer import RehabAnalyzer

from .camera_level import CameraLevelEstimator
from .posture import calculate_posture
from .video_encoding import finalize_browser_video, open_intermediate_writer

MAX_LIVE_WINDOW_FRAMES = 180
DEFAULT_ANALYSIS_INTERVAL = 3
# A browser tab can close without calling DELETE, so abandoned sessions must
# expire on their own — otherwise each one leaks a pose model + analyzer +
# rolling frame buffer for the lifetime of the process.
LIVE_SESSION_TTL_SECONDS = 600.0
MAX_LIVE_SESSIONS = 32
_POSE_PROCESSING_LOCK = threading.Lock()


def _live_performance(snapshot: Optional[Any]) -> Dict[str, Any]:
    if snapshot is None:
        return {
            "received_frames": 0,
            "processed_frames": 0,
            "dropped_frames": 0,
            "queue_depth": 0,
            "inference_fps": 0.0,
            "latency_p50_ms": 0.0,
            "latency_p95_ms": 0.0,
            "provider": "unloaded",
        }
    stats = snapshot.stats
    return {
        "received_frames": stats.received_frames,
        "processed_frames": stats.processed_frames,
        "dropped_frames": stats.dropped_frames,
        "queue_depth": stats.queue_depth,
        "inference_fps": round(stats.inference_fps, 2),
        "latency_p50_ms": round(stats.latency_p50_ms, 2),
        "latency_p95_ms": round(stats.latency_p95_ms, 2),
        "provider": getattr(getattr(snapshot, "pose", None), "provider", "unknown"),
    }


def _normalize_keypoints(
    keypoints: Dict[str, Dict[str, float]],
    width: int,
    height: int,
) -> Dict[str, Dict[str, float]]:
    if width <= 0 or height <= 0:
        return {}
    return {
        name: {
            "x": round(float(point["x"]) / float(width), 4),
            "y": round(float(point["y"]) / float(height), 4),
        }
        for name, point in keypoints.items()
        if "x" in point and "y" in point
    }


def _keypoint_bbox(
    keypoints: Dict[str, Dict[str, float]],
    width: int,
    height: int,
) -> Optional[tuple]:
    if not keypoints:
        return None
    xs = [float(point["x"]) for point in keypoints.values() if "x" in point and "y" in point]
    ys = [float(point["y"]) for point in keypoints.values() if "x" in point and "y" in point]
    if not xs or not ys:
        return None
    pad_x = width * 0.08
    pad_y = height * 0.08
    return (
        max(0, int(min(xs) - pad_x)),
        max(0, int(min(ys) - pad_y)),
        min(width, int(max(xs) + pad_x)),
        min(height, int(max(ys) + pad_y)),
    )


class LiveRehabSession:
    """Own mutable analysis state for one browser camera session."""

    def __init__(
        self,
        protocol: str,
        fps: float,
        pose_processor: Optional[Any] = None,
        live_engine: Optional[Any] = None,
        analyzer: Optional[Any] = None,
        camera_level: Optional[Any] = None,
        max_frames: int = MAX_LIVE_WINDOW_FRAMES,
        analysis_interval: int = DEFAULT_ANALYSIS_INTERVAL,
    ) -> None:
        self.id = uuid.uuid4().hex[:16]
        self.protocol = protocol
        self.fps = fps if fps > 0 else 5.0
        if pose_processor is None:
            backend = get_gemx_pose_backend()
            self.pose_processor = BiomechanicsVisualizer(
                trajectory_length=20,
                pose_backend=backend,
            )
            self.live_engine = live_engine or GemXLiveEngine(
                backend,
                temporal_inference=GemXTemporalWindowProcessor(backend, fps=self.fps),
                temporal_window=120,
                temporal_stride=30,
                minimum_temporal_frames=120,
            )
        else:
            self.pose_processor = pose_processor
            self.live_engine = live_engine
        self.analyzer = analyzer or RehabAnalyzer(fps=self.fps)
        self.camera_level = camera_level or CameraLevelEstimator()
        self.keypoint_frames: Deque[Dict[str, Dict[str, float]]] = deque(maxlen=max_frames)
        self.analysis_interval = max(1, analysis_interval)
        self.frame_count = 0
        self.latest_update: Optional[Dict[str, Any]] = None
        self.last_active = time.monotonic()
        self._report: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()

    @property
    def keypoint_count(self) -> int:
        return len(self.keypoint_frames)

    def process_frame(self, frame: np.ndarray, calibrate: bool = False) -> Dict[str, Any]:
        """Analyze one frame and return the latest live UI payload."""
        with self._lock:
            self.frame_count += 1
            self.last_active = time.monotonic()
            if self.live_engine is not None:
                pose = self.live_engine.process_frame(frame)
                with _POSE_PROCESSING_LOCK:
                    _, pose_data = self.pose_processor.process_frame(
                        frame,
                        self.frame_count,
                        pose=pose,
                    )
            else:
                with _POSE_PROCESSING_LOCK:
                    _, pose_data = self.pose_processor.process_frame(frame, self.frame_count)
            height, width = frame.shape[:2]
            raw_keypoints = pose_data.get("keypoints", {}) if pose_data.get("has_pose") else {}
            normalized = _normalize_keypoints(raw_keypoints, width, height)
            if raw_keypoints:
                self.keypoint_frames.append(raw_keypoints)
            if self.keypoint_frames and (self._report is None or self.frame_count % self.analysis_interval == 0):
                self._report = self.analyzer.analyze(
                    list(self.keypoint_frames),
                    protocol=self.protocol,
                )

            posture = calculate_posture(normalized)
            athlete_bbox = _keypoint_bbox(raw_keypoints, width, height)
            level = (
                self.camera_level.calibrate(frame, athlete_bbox=athlete_bbox)
                if calibrate
                else self.camera_level.measure(frame, athlete_bbox=athlete_bbox)
            )
            live_snapshot = self.live_engine.snapshot() if self.live_engine is not None else None
            self.latest_update = {
                "session_id": self.id,
                "sequence": self.frame_count,
                "pose_detected": bool(raw_keypoints),
                "landmarks": normalized,
                "posture": posture,
                "camera_level": level,
                "report": self._report,
                "motion_3d": live_snapshot.motion_3d if live_snapshot else None,
                "motion_3d_age_ms": live_snapshot.motion_3d_age_ms if live_snapshot else None,
                "temporal_error": live_snapshot.temporal_error if live_snapshot else None,
                "performance": _live_performance(live_snapshot),
            }
            return self.latest_update

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self.last_active = time.monotonic()
            if self.latest_update is not None:
                return dict(self.latest_update)
            return {
                "session_id": self.id,
                "sequence": self.frame_count,
                "pose_detected": False,
                "landmarks": {},
                "posture": {"available": False},
                "camera_level": {
                    "angle_deg": None,
                    "confidence": 0.0,
                    "status": "uncalibrated",
                    "relative": True,
                },
                "report": None,
                "motion_3d": None,
                "motion_3d_age_ms": None,
                "temporal_error": None,
                "performance": _live_performance(None),
            }

    def close(self) -> None:
        if self.live_engine is not None:
            self.live_engine.close()


class LiveRehabRegistry:
    """Thread-safe in-memory registry for local live rehabilitation sessions."""

    def __init__(
        self,
        session_factory: Optional[Callable[[str, float], LiveRehabSession]] = None,
        ttl_seconds: float = LIVE_SESSION_TTL_SECONDS,
        max_sessions: int = MAX_LIVE_SESSIONS,
    ) -> None:
        self._session_factory = session_factory or (lambda protocol, fps: LiveRehabSession(protocol=protocol, fps=fps))
        self._sessions: Dict[str, LiveRehabSession] = {}
        self._ttl = ttl_seconds
        self._max = max(1, max_sessions)
        self._lock = threading.Lock()

    def _purge_locked(self) -> int:
        """Drop idle sessions. Caller must hold ``self._lock``."""
        now = time.monotonic()
        stale = [sid for sid, session in self._sessions.items() if now - session.last_active > self._ttl]
        for sid in stale:
            session = self._sessions.pop(sid, None)
            if session is not None and hasattr(session, "close"):
                session.close()
        return len(stale)

    def create(self, protocol: str, fps: float) -> LiveRehabSession:
        session = self._session_factory(protocol, fps)
        with self._lock:
            self._purge_locked()
            # Even after purging, bound memory by evicting the least-recently
            # active session if we are still at capacity.
            while len(self._sessions) >= self._max:
                oldest = min(self._sessions.values(), key=lambda item: item.last_active)
                removed = self._sessions.pop(oldest.id, None)
                if removed is not None and hasattr(removed, "close"):
                    removed.close()
            self._sessions[session.id] = session
        return session

    def get(self, session_id: str) -> Optional[LiveRehabSession]:
        with self._lock:
            return self._sessions.get(session_id)

    def delete(self, session_id: str) -> bool:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None and hasattr(session, "close"):
            session.close()
        return session is not None

    def purge_expired(self) -> int:
        """Public hook for a scheduler/health check to reap idle sessions."""
        with self._lock:
            return self._purge_locked()

    def active_count(self) -> int:
        with self._lock:
            return len(self._sessions)


def analyze_rehabilitation_video(
    video_path: Path,
    output_dir: Path,
    protocol: str,
    fps: float,
    on_progress: Optional[Callable[[int, str], None]] = None,
    *,
    gemx_video_provider: Optional[Callable[[Path, Path], UploadedGemXResult]] = None,
) -> Dict[str, Any]:
    """Run the existing rehabilitation pipeline for an uploaded video."""

    def progress(pct: int, label: str) -> None:
        if on_progress:
            on_progress(pct, label)

    output_dir.mkdir(parents=True, exist_ok=True)
    progress(2, "Running NVIDIA GEM-X whole-body 3D analysis")
    gemx_provider = gemx_video_provider or analyze_uploaded_video
    gemx_video = gemx_provider(video_path, output_dir / "gemx")
    progress(8, "Extracting frames")
    frame_result = extract_frames_from_video(
        str(video_path),
        output_dir=str(output_dir / "frames"),
        fps=fps,
    )
    frames = frame_result.get("frames", [])
    if not frames:
        raise ValueError("No frames extracted from video")

    visualizer = BiomechanicsVisualizer(trajectory_length=30)
    analyzer = RehabAnalyzer(fps=fps)
    keypoint_frames = []
    annotated_frames = []
    frame_size = None

    for index, frame_info in enumerate(frames):
        frame_path = Path(frame_info["path"] if isinstance(frame_info, dict) else frame_info)
        frame = cv2.imread(str(frame_path))
        if frame is None:
            keypoint_frames.append({})
            continue
        if frame_size is None:
            frame_size = (frame.shape[1], frame.shape[0])
        if gemx_video.keypoint_frames:
            source_index = round(index * (len(gemx_video.keypoint_frames) - 1) / max(1, len(frames) - 1))
            canonical = {
                name: GemXLandmark(
                    x=float(point[0]),
                    y=float(point[1]),
                    normalized_x=float(point[0]) / frame.shape[1],
                    normalized_y=float(point[1]) / frame.shape[0],
                    confidence=1.0,
                )
                for name, point in gemx_video.keypoint_frames[source_index].items()
            }
            pose = GemXFramePose(
                canonical=canonical,
                provider=str(gemx_video.engine.get("provider", "CoreMLExecutionProvider")),
                detected=bool(canonical),
            )
        else:
            pose = GemXFramePose(detected=False)
        with _POSE_PROCESSING_LOCK:
            annotated, pose_data = visualizer.process_frame(frame, index, pose=pose)
        annotated_frames.append(annotated)
        keypoint_frames.append(pose_data.get("keypoints", {}) if pose_data.get("has_pose") else {})
        if index % 10 == 0:
            progress(15 + int(55 * index / max(1, len(frames))), "Detecting posture")

    progress(72, "Calculating ROM and symmetry")
    report = analyzer.analyze(keypoint_frames, protocol=protocol)
    annotated_path = output_dir / "annotated.mp4"
    if frame_size and annotated_frames:
        writer, intermediate_path = open_intermediate_writer(
            annotated_path,
            fps=fps,
            frame_size=frame_size,
        )
        target = report.get("target_metrics", {})
        left_rom = float(target.get("left", {}).get("rom", 0.0))
        right_rom = float(target.get("right", {}).get("rom", 0.0))
        asymmetry = float(report.get("symmetry", {}).get("asymmetry_index", 0.0))
        overlay = f"ROM  L {left_rom:.0f} / R {right_rom:.0f} deg   Asymmetry {asymmetry:.0f}%"
        overlay_y = max(20, frame_size[1] - 16)
        for annotated in annotated_frames:
            cv2.putText(
                annotated,
                overlay,
                (12, overlay_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 255, 180),
                2,
                cv2.LINE_AA,
            )
            writer.write(annotated)
        writer.release()
        finalize_browser_video(intermediate_path, annotated_path)
    progress(100, "Done")
    return {
        "report": report,
        "frames_total": len(frames),
        "frames_with_pose": sum(1 for item in keypoint_frames if item),
        "video_path": "annotated.mp4" if annotated_path.exists() else None,
        "engine": dict(gemx_video.engine),
        "motion_3d": dict(gemx_video.motion_3d),
    }


registry = LiveRehabRegistry()
