import threading
import time
from pathlib import Path

import numpy as np
import pytest

from video_analysis.gemx_engine.backend import GemXPoseBackend
from video_analysis.gemx_engine.vendor import VendorVideoResult


class FakeRuntime:
    provider = "CoreMLExecutionProvider"
    models_ready = True
    model_version = "test-gemx"

    def __init__(self) -> None:
        self.closed = False
        self.frame_calls = 0

    def infer_frame(self, frame: np.ndarray, track_id=None):
        self.frame_calls += 1
        points = np.zeros((77, 3), dtype=np.float32)
        points[12] = [50.0, 25.0, 0.9]
        return points, 7 if track_id is None else track_id

    def infer_video(self, video_path: Path, output_dir: Path) -> VendorVideoResult:
        points = np.zeros((2, 77, 3), dtype=np.float32)
        points[:, 12] = [50.0, 25.0, 0.9]
        return VendorVideoResult(
            keypoints=points,
            width=100,
            height=50,
            output_dir=output_dir,
            pose_path=output_dir / "hpe_results.pt",
        )

    def close(self) -> None:
        self.closed = True


def test_backend_loads_runtime_lazily_once_and_maps_frame() -> None:
    runtime = FakeRuntime()
    loads = 0

    def factory():
        nonlocal loads
        loads += 1
        return runtime

    backend = GemXPoseBackend(runtime_factory=factory)
    assert loads == 0

    first = backend.process_frame(np.zeros((50, 100, 3), dtype=np.uint8))
    second = backend.process_frame(np.zeros((50, 100, 3), dtype=np.uint8))

    assert loads == 1
    assert runtime.frame_calls == 2
    assert first.canonical["left_shoulder"].normalized_x == 0.5
    assert first.track_id == 7
    assert first.provider == "CoreMLExecutionProvider"
    assert second.detected is True


def test_backend_reports_health_and_releases_runtime() -> None:
    runtime = FakeRuntime()
    backend = GemXPoseBackend(runtime_factory=lambda: runtime)

    backend.process_frame(np.zeros((50, 100, 3), dtype=np.uint8))
    health = backend.health()
    backend.close()

    assert health.ready is True
    assert health.models_ready is True
    assert health.provider == "CoreMLExecutionProvider"
    assert health.model_version == "test-gemx"
    assert runtime.closed is True


def test_backend_surfaces_inference_errors_in_health() -> None:
    class BrokenRuntime(FakeRuntime):
        def infer_frame(self, frame: np.ndarray, track_id=None):
            raise RuntimeError("model exploded")

    backend = GemXPoseBackend(runtime_factory=BrokenRuntime)

    with pytest.raises(RuntimeError, match="model exploded"):
        backend.process_frame(np.zeros((50, 100, 3), dtype=np.uint8))

    assert backend.health().ready is False
    assert backend.health().last_error == "model exploded"


def test_backend_maps_all_video_frames_and_3d_artifacts(tmp_path: Path) -> None:
    backend = GemXPoseBackend(runtime_factory=FakeRuntime)

    result = backend.process_video(tmp_path / "clip.mp4", tmp_path / "analysis")

    assert len(result.frames) == 2
    assert result.frames[0].canonical["left_shoulder"].normalized_y == 0.5
    assert result.motion.frame_count == 2
    assert result.motion.pose_path == str(tmp_path / "analysis" / "hpe_results.pt")


def test_temporal_video_inference_does_not_block_live_frames(tmp_path: Path) -> None:
    video_started = threading.Event()
    release_video = threading.Event()

    class SlowVideoRuntime(FakeRuntime):
        def infer_video(self, video_path: Path, output_dir: Path) -> VendorVideoResult:
            video_started.set()
            release_video.wait(timeout=2)
            return super().infer_video(video_path, output_dir)

    backend = GemXPoseBackend(runtime_factory=SlowVideoRuntime)
    worker = threading.Thread(
        target=backend.process_video,
        args=(tmp_path / "clip.mp4", tmp_path / "analysis"),
    )
    worker.start()
    assert video_started.wait(timeout=1)

    started = time.perf_counter()
    pose = backend.process_frame(np.zeros((50, 100, 3), dtype=np.uint8))
    elapsed = time.perf_counter() - started

    release_video.set()
    worker.join(timeout=1)
    assert pose.detected is True
    assert elapsed < 0.2
