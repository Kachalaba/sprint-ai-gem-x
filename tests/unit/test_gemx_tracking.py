import threading
import time

import numpy as np

from video_analysis.gemx_engine.tracking import GemXOpticalFlowTracker


def _shift_flow(previous, current, points):
    moved = points.copy()
    moved[:, 0] += 1.0
    return moved


def test_tracker_runs_gemx_once_then_updates_landmarks_with_fast_flow() -> None:
    calls = 0

    def infer(frame, track_id):
        nonlocal calls
        calls += 1
        points = np.zeros((77, 3), dtype=np.float32)
        points[:, 2] = 0.9
        return points, 4

    tracker = GemXOpticalFlowTracker(infer, flow=_shift_flow, correction_interval=60)
    frame = np.zeros((20, 20, 3), dtype=np.uint8)

    first, _ = tracker.update(frame)
    second, track_id = tracker.update(frame)

    tracker.close()
    assert calls == 1
    assert track_id == 4
    assert first[0, 0] == 0.0
    assert second[0, 0] == 1.0


def test_background_gemx_correction_never_blocks_live_flow() -> None:
    correction_started = threading.Event()
    release_correction = threading.Event()
    calls = 0

    def infer(frame, track_id):
        nonlocal calls
        calls += 1
        points = np.zeros((77, 3), dtype=np.float32)
        points[:, 2] = 0.9
        if calls > 1:
            correction_started.set()
            release_correction.wait(timeout=2)
        return points, 2

    tracker = GemXOpticalFlowTracker(infer, flow=_shift_flow, correction_interval=0)
    frame = np.zeros((20, 20, 3), dtype=np.uint8)
    tracker.update(frame)
    tracker.update(frame)
    assert correction_started.wait(timeout=1)

    started = time.perf_counter()
    points, _ = tracker.update(frame)
    elapsed = time.perf_counter() - started

    release_correction.set()
    tracker.close()
    assert elapsed < 0.1
    assert points[0, 0] >= 1.0
