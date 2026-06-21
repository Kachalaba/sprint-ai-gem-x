"""Low-latency optical-flow lane seeded and corrected by NVIDIA GEM-X."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable, Deque, Optional

import cv2
import numpy as np

FullInference = Callable[[np.ndarray, Optional[int]], tuple[np.ndarray, int]]
FlowFunction = Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray]


def _pyramidal_flow(previous: np.ndarray, current: np.ndarray, points: np.ndarray) -> np.ndarray:
    moved = np.asarray(points, dtype=np.float32).copy()
    valid_indices = np.flatnonzero(moved[:, 2] > 0.05)
    if not len(valid_indices):
        return moved
    source = moved[valid_indices, :2].reshape(-1, 1, 2)
    target, status, _error = cv2.calcOpticalFlowPyrLK(
        previous,
        current,
        source,
        None,
        winSize=(31, 31),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.01),
    )
    if target is None or status is None:
        moved[valid_indices, 2] *= 0.8
        return moved
    good = status.reshape(-1).astype(bool)
    moved[valid_indices[good], :2] = target.reshape(-1, 2)[good]
    moved[valid_indices[good], 2] *= 0.998
    moved[valid_indices[~good], 2] *= 0.8
    return moved


class GemXOpticalFlowTracker:
    """Return a pose every frame while full GEM-X corrections run off-lane."""

    def __init__(
        self,
        full_inference: FullInference,
        *,
        flow: FlowFunction = _pyramidal_flow,
        correction_interval: float = 0.5,
        history_frames: int = 240,
    ) -> None:
        self._full_inference = full_inference
        self._flow = flow
        self._correction_interval = max(0.0, float(correction_interval))
        self._history: Deque[tuple[int, np.ndarray]] = deque(maxlen=max(30, history_frames))
        self._lock = threading.Lock()
        self._sequence = 0
        self._previous_gray: Optional[np.ndarray] = None
        self._points: Optional[np.ndarray] = None
        self._track_id: Optional[int] = None
        self._last_correction_at = 0.0
        self._correction_thread: Optional[threading.Thread] = None
        self._correction_active = False
        self._pending: Optional[tuple[int, np.ndarray, int]] = None
        self._correction_error: Optional[str] = None
        self._closed = False

    def update(self, frame: np.ndarray, track_id: Optional[int] = None) -> tuple[np.ndarray, int]:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if self._points is None:
            points, resolved = self._full_inference(frame, track_id)
            with self._lock:
                self._sequence = 1
                self._previous_gray = gray
                self._points = np.asarray(points, dtype=np.float32).copy()
                self._track_id = resolved
                self._history.append((1, gray.copy()))
                self._last_correction_at = time.monotonic()
            return self._points.copy(), resolved

        with self._lock:
            self._sequence += 1
            sequence = self._sequence
            self._history.append((sequence, gray.copy()))
            previous = self._previous_gray
            points = self._points.copy()
            resolved = self._track_id if self._track_id is not None else (track_id or 0)
            pending = self._pending
            if pending is not None and pending[0] == sequence - 1:
                points = pending[1].copy()
                resolved = pending[2]
                self._pending = None

        assert previous is not None
        points = self._flow(previous, gray, points)

        with self._lock:
            self._previous_gray = gray
            self._points = points
            self._track_id = resolved
            should_correct = (
                not self._closed
                and not self._correction_active
                and time.monotonic() - self._last_correction_at >= self._correction_interval
            )
            if should_correct:
                self._correction_active = True
                worker = threading.Thread(
                    target=self._correct_and_catch_up,
                    args=(frame.copy(), sequence, gray.copy(), resolved),
                    name="gemx-pose-correction",
                    daemon=True,
                )
                self._correction_thread = worker
                worker.start()
        return points.copy(), resolved

    def close(self) -> None:
        with self._lock:
            self._closed = True
            worker = self._correction_thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=10.0)

    @property
    def correction_error(self) -> Optional[str]:
        with self._lock:
            return self._correction_error

    def _correct_and_catch_up(
        self,
        frame: np.ndarray,
        base_sequence: int,
        base_gray: np.ndarray,
        track_id: int,
    ) -> None:
        try:
            points, resolved = self._full_inference(frame, track_id)
            points = np.asarray(points, dtype=np.float32)
            cursor = base_sequence
            previous = base_gray
            while True:
                with self._lock:
                    newer = [(seq, gray.copy()) for seq, gray in self._history if seq > cursor]
                    latest = self._sequence
                    closed = self._closed
                for sequence, gray in newer:
                    points = self._flow(previous, gray, points)
                    previous = gray
                    cursor = sequence
                if closed or cursor >= latest:
                    break
                time.sleep(0)
            with self._lock:
                if not self._closed and cursor == self._sequence:
                    self._pending = (cursor, points.copy(), resolved)
                    self._last_correction_at = time.monotonic()
                    self._correction_error = None
        except Exception as exc:
            with self._lock:
                self._correction_error = str(exc)
                self._last_correction_at = time.monotonic()
        finally:
            with self._lock:
                self._correction_active = False
