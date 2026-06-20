import threading
import time

import numpy as np

from video_analysis.gemx_engine.backend import GemXVideoAnalysis
from video_analysis.gemx_engine.live import GemXLiveEngine, GemXTemporalWindowProcessor
from video_analysis.gemx_engine.types import GemX3DMotion, GemXFramePose


class FakeBackend:
    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.processed = []

    def process_frame(self, frame: np.ndarray, track_id=None) -> GemXFramePose:
        time.sleep(self.delay)
        marker = int(frame[0, 0, 0])
        self.processed.append(marker)
        return GemXFramePose(track_id=track_id, provider="CoreMLExecutionProvider", detected=True)


def frame(marker: int) -> np.ndarray:
    return np.full((8, 8, 3), marker, dtype=np.uint8)


def test_async_fast_lane_drops_old_pending_frames() -> None:
    backend = FakeBackend(delay=0.05)
    engine = GemXLiveEngine(backend, queue_size=1)
    try:
        engine.submit_frame(frame(1))
        time.sleep(0.01)
        engine.submit_frame(frame(2))
        engine.submit_frame(frame(3))
        assert engine.wait_for_sequence(2, timeout=1.0)

        snapshot = engine.snapshot()
        assert backend.processed[-1] == 3
        assert snapshot.stats.received_frames == 3
        assert snapshot.stats.dropped_frames >= 1
    finally:
        engine.close()


def test_temporal_lane_does_not_block_sync_pose() -> None:
    temporal_started = threading.Event()

    def temporal(frames):
        temporal_started.set()
        time.sleep(0.2)
        return {"frames": len(frames)}

    engine = GemXLiveEngine(
        FakeBackend(),
        temporal_inference=temporal,
        temporal_stride=1,
        minimum_temporal_frames=1,
    )
    try:
        started = time.perf_counter()
        pose = engine.process_frame(frame(1))
        elapsed = time.perf_counter() - started

        assert pose.detected is True
        assert elapsed < 0.1
        assert temporal_started.wait(timeout=0.2)
        assert engine.wait_for_motion(timeout=1.0)
        assert engine.snapshot().motion_3d == {"frames": 1}
    finally:
        engine.close()


def test_temporal_failures_are_visible_and_fast_lane_keeps_working() -> None:
    def broken_temporal(frames):
        raise RuntimeError("3d failed")

    engine = GemXLiveEngine(
        FakeBackend(),
        temporal_inference=broken_temporal,
        temporal_stride=1,
        minimum_temporal_frames=1,
    )
    try:
        first = engine.process_frame(frame(1))
        assert engine.wait_for_temporal_idle(timeout=1.0)
        second = engine.process_frame(frame(2))

        assert first.detected and second.detected
        assert engine.snapshot().temporal_error == "3d failed"
    finally:
        engine.close()


def test_close_stops_workers_idempotently() -> None:
    engine = GemXLiveEngine(FakeBackend())
    engine.close()
    engine.close()

    assert engine.closed is True


def test_temporal_window_processor_encodes_frames_for_full_gemx(tmp_path) -> None:
    calls = []

    class VideoBackend:
        def process_video(self, video_path, output_dir):
            calls.append((video_path, output_dir, video_path.exists()))
            return GemXVideoAnalysis(
                frames=(),
                motion=GemX3DMotion(frame_count=2, output_dir=str(output_dir)),
            )

    processor = GemXTemporalWindowProcessor(
        VideoBackend(),
        fps=15.0,
        work_root=tmp_path,
    )

    result = processor([frame(1), frame(2)])

    assert calls[0][2] is True
    assert result["frame_count"] == 2
    assert result["output_dir"].startswith(str(tmp_path))
