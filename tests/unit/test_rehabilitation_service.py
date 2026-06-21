"""Tests for stateful web rehabilitation sessions."""

import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from backend.app.services import rehabilitation
from backend.app.services.rehabilitation import LiveRehabRegistry, LiveRehabSession
from video_analysis.gemx_engine.video import UploadedGemXResult


class _FakePoseProcessor:
    def process_frame(self, frame, index, bbox=None):
        return frame, {
            "has_pose": True,
            "keypoints": {
                "left_shoulder": {"x": 30, "y": 30},
                "right_shoulder": {"x": 70, "y": 34},
                "left_hip": {"x": 36, "y": 62},
                "right_hip": {"x": 66, "y": 60},
                "left_elbow": {"x": 28, "y": 45},
                "right_elbow": {"x": 72, "y": 45},
                "left_wrist": {"x": 25, "y": 60},
                "right_wrist": {"x": 75, "y": 60},
                "left_knee": {"x": 38, "y": 78},
                "right_knee": {"x": 64, "y": 78},
                "left_ankle": {"x": 39, "y": 95},
                "right_ankle": {"x": 63, "y": 95},
            },
        }


class _FakeAnalyzer:
    def analyze(self, keypoints, protocol):
        return {
            "protocol": protocol,
            "total_correct_reps": len(keypoints),
            "completion_score": 82.0,
            "target_metrics": {
                "left": {"rom": 84.0},
                "right": {"rom": 81.0},
            },
            "symmetry": {"asymmetry_index": 3.6, "score": 96.4},
        }


class _FakeLevel:
    def __init__(self):
        self.last_bbox = None

    def calibrate(self, frame, athlete_bbox=None):
        self.last_bbox = athlete_bbox
        return {"angle_deg": 0.0, "confidence": 1.0, "status": "level", "relative": True}

    def measure(self, frame, athlete_bbox=None):
        self.last_bbox = athlete_bbox
        return {"angle_deg": 0.4, "confidence": 0.9, "status": "level", "relative": True}


def _session(max_frames=3):
    return LiveRehabSession(
        protocol="shoulder_flexion",
        fps=5.0,
        pose_processor=_FakePoseProcessor(),
        analyzer=_FakeAnalyzer(),
        camera_level=_FakeLevel(),
        max_frames=max_frames,
        analysis_interval=1,
    )


def test_live_session_keeps_bounded_keypoint_window():
    session = _session(max_frames=3)
    frame = np.zeros((100, 100, 3), dtype=np.uint8)

    for _ in range(5):
        update = session.process_frame(frame)

    assert session.keypoint_count == 3
    assert update["report"]["protocol"] == "shoulder_flexion"
    assert update["report"]["total_correct_reps"] == 3


def test_live_session_normalizes_landmarks_and_calibrates():
    session = _session()

    update = session.process_frame(
        np.zeros((100, 100, 3), dtype=np.uint8),
        calibrate=True,
    )

    assert update["landmarks"]["left_shoulder"] == {"x": 0.3, "y": 0.3}
    assert update["posture"]["available"] is True
    assert update["camera_level"]["angle_deg"] == 0.0


def test_registry_creates_and_deletes_sessions():
    registry = LiveRehabRegistry(session_factory=lambda protocol, fps: _session())

    session = registry.create("shoulder_flexion", 5.0)

    assert registry.get(session.id) is session
    assert registry.delete(session.id) is True
    assert registry.get(session.id) is None


def test_registry_purges_idle_sessions():
    registry = LiveRehabRegistry(
        session_factory=lambda protocol, fps: _session(),
        ttl_seconds=10.0,
    )

    session = registry.create("shoulder_flexion", 5.0)
    session.last_active = time.monotonic() - 999.0

    assert registry.purge_expired() == 1
    assert registry.get(session.id) is None


def test_registry_evicts_oldest_when_at_capacity():
    registry = LiveRehabRegistry(
        session_factory=lambda protocol, fps: _session(),
        max_sessions=2,
    )

    first = registry.create("shoulder_flexion", 5.0)
    first.last_active = time.monotonic() - 100.0  # mark as least-recently active
    second = registry.create("shoulder_flexion", 5.0)
    third = registry.create("shoulder_flexion", 5.0)

    assert registry.active_count() == 2
    assert registry.get(first.id) is None
    assert registry.get(second.id) is second
    assert registry.get(third.id) is third


def test_live_session_excludes_detected_body_from_camera_level():
    level = _FakeLevel()
    session = LiveRehabSession(
        protocol="shoulder_flexion",
        fps=5.0,
        pose_processor=_FakePoseProcessor(),
        analyzer=_FakeAnalyzer(),
        camera_level=level,
        analysis_interval=1,
    )

    session.process_frame(np.zeros((100, 100, 3), dtype=np.uint8), calibrate=True)

    assert level.last_bbox is not None
    x1, y1, x2, y2 = level.last_bbox
    assert x1 < 25
    assert y1 < 30
    assert x2 > 75
    assert y2 > 95


def test_live_session_uses_two_lane_engine_and_exposes_diagnostics():
    pose_token = object()

    class FakeLiveEngine:
        def process_frame(self, frame):
            return pose_token

        def snapshot(self):
            return SimpleNamespace(
                motion_3d={"window": 120},
                motion_3d_age_ms=25.0,
                temporal_error=None,
                stats=SimpleNamespace(
                    received_frames=1,
                    processed_frames=1,
                    dropped_frames=0,
                    queue_depth=0,
                    inference_fps=24.0,
                    latency_p50_ms=40.0,
                    latency_p95_ms=48.0,
                ),
            )

        def close(self):
            pass

    class PoseAwareProcessor(_FakePoseProcessor):
        def process_frame(self, frame, index, bbox=None, pose=None):
            assert pose is pose_token
            return super().process_frame(frame, index, bbox)

    session = LiveRehabSession(
        protocol="shoulder_flexion",
        fps=5.0,
        pose_processor=PoseAwareProcessor(),
        live_engine=FakeLiveEngine(),
        analyzer=_FakeAnalyzer(),
        camera_level=_FakeLevel(),
    )

    update = session.process_frame(np.zeros((100, 100, 3), dtype=np.uint8))

    assert update["motion_3d"] == {"window": 120}
    assert update["motion_3d_age_ms"] == 25.0
    assert update["performance"]["inference_fps"] == 24.0


def test_registry_cleanup_closes_live_engine():
    closed = []

    class ClosableSession:
        def __init__(self):
            self.id = "closable"
            self.last_active = time.monotonic()

        def close(self):
            closed.append(True)

    registry = LiveRehabRegistry(session_factory=lambda protocol, fps: ClosableSession())
    registry.create("shoulder_flexion", 5.0)

    assert registry.delete("closable") is True
    assert closed == [True]


def test_uploaded_rehab_reuses_temporal_gemx_keypoints(tmp_path: Path, monkeypatch):
    points = {
        "left_shoulder": (30.0, 30.0),
        "right_shoulder": (70.0, 30.0),
        "left_elbow": (25.0, 50.0),
        "right_elbow": (75.0, 50.0),
        "left_wrist": (20.0, 70.0),
        "right_wrist": (80.0, 70.0),
        "left_hip": (40.0, 65.0),
        "right_hip": (60.0, 65.0),
    }

    def gemx_provider(video_path, output_dir):
        return UploadedGemXResult(
            keypoint_frames=(points,),
            engine={"name": "nvidia-gem-x"},
            motion_3d={"pose_path": "hpe_results.pt"},
        )

    monkeypatch.setattr(
        rehabilitation,
        "extract_frames_from_video",
        lambda *args, **kwargs: {"frames": [{"path": "frame.jpg"}]},
    )
    monkeypatch.setattr(rehabilitation.cv2, "imread", lambda path: np.zeros((100, 100, 3), dtype=np.uint8))
    monkeypatch.setattr(rehabilitation, "finalize_browser_video", lambda *args: None)

    class Writer:
        def write(self, frame):
            pass

        def release(self):
            pass

    monkeypatch.setattr(
        rehabilitation,
        "open_intermediate_writer",
        lambda *args, **kwargs: (Writer(), tmp_path / "intermediate.mp4"),
    )

    result = rehabilitation.analyze_rehabilitation_video(
        tmp_path / "input.mp4",
        tmp_path / "output",
        "shoulder_flexion",
        15.0,
        gemx_video_provider=gemx_provider,
    )

    assert result["frames_with_pose"] == 1
    assert result["report"]["valid_frames"] == 1
