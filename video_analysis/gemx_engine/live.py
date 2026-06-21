"""Two-lane live GEM-X processing with bounded latency."""

from __future__ import annotations

import queue
import shutil
import statistics
import tempfile
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Optional, Sequence

import numpy as np

from .backend import GemXPoseBackend
from .types import GemXFramePose


@dataclass(frozen=True)
class GemXLiveStats:
    received_frames: int
    processed_frames: int
    dropped_frames: int
    queue_depth: int
    inference_fps: float
    latency_p50_ms: float
    latency_p95_ms: float


@dataclass(frozen=True)
class GemXLiveSnapshot:
    sequence: int
    pose: Optional[GemXFramePose]
    motion_3d: Any
    motion_3d_age_ms: Optional[float]
    temporal_error: Optional[str]
    stats: GemXLiveStats


@dataclass(frozen=True)
class _QueuedFrame:
    frame: np.ndarray
    track_id: Optional[int]


_STOP = object()


class GemXTemporalWindowProcessor:
    """Encode a rolling frame window and run the official full 3D pipeline."""

    def __init__(
        self,
        backend: GemXPoseBackend,
        *,
        fps: float,
        work_root: Optional[Path] = None,
        max_inference_frames: int = 3,
    ) -> None:
        self._backend = backend
        self._fps = max(1.0, float(fps))
        self._owns_root = work_root is None
        self._root = Path(work_root or tempfile.mkdtemp(prefix="sprint-gemx-live-"))
        self._root.mkdir(parents=True, exist_ok=True)
        self._counter = 0
        self._max_inference_frames = max(1, int(max_inference_frames))
        self._lock = threading.Lock()
        self._active_calls = 0
        self._closed = False

    def __call__(self, frames: Sequence[np.ndarray]) -> dict[str, Any]:
        with self._lock:
            if self._closed:
                raise RuntimeError("GEM-X temporal processor is closed")
            self._active_calls += 1
        try:
            return self._process(frames)
        finally:
            cleanup = False
            with self._lock:
                self._active_calls -= 1
                cleanup = self._closed and self._active_calls == 0 and self._owns_root
            if cleanup:
                shutil.rmtree(self._root, ignore_errors=True)

    def _process(self, frames: Sequence[np.ndarray]) -> dict[str, Any]:
        if not frames:
            raise ValueError("A temporal GEM-X window cannot be empty")
        if len(frames) > self._max_inference_frames:
            indices = np.linspace(0, len(frames) - 1, self._max_inference_frames, dtype=int)
            frames = [frames[int(index)] for index in indices]
        height, width = frames[0].shape[:2]
        with self._lock:
            self._counter += 1
            sequence = self._counter
        video_path = self._root / f"window-{sequence:04d}.mp4"
        output_dir = self._root / f"analysis-{sequence:04d}"

        import cv2

        writer = cv2.VideoWriter(
            str(video_path),
            cv2.VideoWriter_fourcc(*"mp4v"),  # type: ignore[attr-defined]
            self._fps,
            (width, height),
        )
        if not writer.isOpened():
            raise RuntimeError("Could not create the temporary GEM-X 3D window video")
        try:
            for frame in frames:
                if frame.shape[:2] != (height, width):
                    frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
                writer.write(frame)
        finally:
            writer.release()

        analysis = self._backend.process_video(video_path, output_dir)
        return asdict(analysis.motion)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            cleanup = self._owns_root and self._active_calls == 0
        if cleanup:
            shutil.rmtree(self._root, ignore_errors=True)


class GemXLiveEngine:
    """Keep newest-frame 2D inference separate from slower temporal 3D work."""

    def __init__(
        self,
        backend: GemXPoseBackend,
        *,
        temporal_inference: Optional[Callable[[Sequence[np.ndarray]], Any]] = None,
        queue_size: int = 1,
        temporal_window: int = 120,
        temporal_stride: int = 30,
        minimum_temporal_frames: int = 30,
    ) -> None:
        if queue_size < 1:
            raise ValueError("queue_size must be positive")
        self._backend = backend
        self._temporal_inference = temporal_inference
        self._temporal_stride = max(1, temporal_stride)
        self._minimum_temporal_frames = max(1, minimum_temporal_frames)
        self._queue: queue.Queue = queue.Queue(maxsize=queue_size)
        self._window: Deque[np.ndarray] = deque(maxlen=max(1, temporal_window))
        self._latencies: Deque[float] = deque(maxlen=300)
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._fast_worker, name="gemx-live-2d", daemon=True)
        self._temporal_thread: Optional[threading.Thread] = None
        self._temporal_active = False
        self._last_temporal_sequence = 0
        self._latest_pose: Optional[GemXFramePose] = None
        self._motion_3d: Any = None
        self._motion_timestamp: Optional[float] = None
        self._temporal_error: Optional[str] = None
        self._sequence = 0
        self._received = 0
        self._processed = 0
        self._dropped = 0
        self._closed = False
        self._worker.start()

    @property
    def closed(self) -> bool:
        return self._closed

    def submit_frame(self, frame: np.ndarray, track_id: Optional[int] = None) -> None:
        """Queue a frame without waiting, replacing an older pending frame."""

        self._ensure_open()
        item = _QueuedFrame(self._validate_frame(frame).copy(), track_id)
        with self._condition:
            self._received += 1
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                pass
            with self._condition:
                self._dropped += 1
            self._queue.put_nowait(item)

    def process_frame(self, frame: np.ndarray, track_id: Optional[int] = None) -> GemXFramePose:
        """Run the fast lane synchronously while temporal work remains asynchronous."""

        self._ensure_open()
        source = self._validate_frame(frame)
        with self._condition:
            self._received += 1
        started = time.perf_counter()
        pose = self._backend.process_frame(source, track_id=track_id)
        latency_ms = (time.perf_counter() - started) * 1000.0
        self._record_result(source, pose, latency_ms)
        return pose

    def snapshot(self) -> GemXLiveSnapshot:
        with self._condition:
            latencies = list(self._latencies)
            p50 = statistics.median(latencies) if latencies else 0.0
            p95 = _percentile(latencies, 0.95) if latencies else 0.0
            age = (time.monotonic() - self._motion_timestamp) * 1000.0 if self._motion_timestamp is not None else None
            stats = GemXLiveStats(
                received_frames=self._received,
                processed_frames=self._processed,
                dropped_frames=self._dropped,
                queue_depth=self._queue.qsize(),
                inference_fps=1000.0 / p50 if p50 > 0 else 0.0,
                latency_p50_ms=p50,
                latency_p95_ms=p95,
            )
            return GemXLiveSnapshot(
                sequence=self._sequence,
                pose=self._latest_pose,
                motion_3d=self._motion_3d,
                motion_3d_age_ms=age,
                temporal_error=self._temporal_error,
                stats=stats,
            )

    def wait_for_sequence(self, sequence: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._sequence < sequence:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True

    def wait_for_motion(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._motion_timestamp is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True

    def wait_for_temporal_idle(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._condition:
            while self._temporal_active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(remaining)
            return True

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                break
        try:
            self._queue.put_nowait(_STOP)
        except queue.Full:
            pass
        if self._worker is not threading.current_thread():
            self._worker.join(timeout=2.0)
        temporal = self._temporal_thread
        if temporal is not None and temporal is not threading.current_thread():
            temporal.join(timeout=2.0)
        close_temporal = getattr(self._temporal_inference, "close", None)
        if callable(close_temporal):
            close_temporal()

    def _fast_worker(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if item is _STOP:
                    return
                assert isinstance(item, _QueuedFrame)
                started = time.perf_counter()
                pose = self._backend.process_frame(item.frame, track_id=item.track_id)
                latency_ms = (time.perf_counter() - started) * 1000.0
                self._record_result(item.frame, pose, latency_ms)
            finally:
                self._queue.task_done()

    def _record_result(self, frame: np.ndarray, pose: GemXFramePose, latency_ms: float) -> None:
        temporal_frames: Optional[list[np.ndarray]] = None
        with self._condition:
            self._latest_pose = pose
            self._latencies.append(float(latency_ms))
            self._window.append(frame.copy())
            self._processed += 1
            self._sequence += 1
            if (
                self._temporal_inference is not None
                and not self._temporal_active
                and len(self._window) >= self._minimum_temporal_frames
                and self._sequence - self._last_temporal_sequence >= self._temporal_stride
            ):
                temporal_frames = list(self._window)
                self._temporal_active = True
                self._last_temporal_sequence = self._sequence
            self._condition.notify_all()

        if temporal_frames is not None:
            thread = threading.Thread(
                target=self._run_temporal,
                args=(temporal_frames,),
                name="gemx-live-3d",
                daemon=True,
            )
            self._temporal_thread = thread
            thread.start()

    def _run_temporal(self, frames: Sequence[np.ndarray]) -> None:
        try:
            assert self._temporal_inference is not None
            result = self._temporal_inference(frames)
            with self._condition:
                self._motion_3d = result
                self._motion_timestamp = time.monotonic()
                self._temporal_error = None
        except Exception as exc:
            with self._condition:
                self._temporal_error = str(exc)
        finally:
            with self._condition:
                self._temporal_active = False
                self._condition.notify_all()

    @staticmethod
    def _validate_frame(frame: np.ndarray) -> np.ndarray:
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
            raise ValueError("Live GEM-X expects a BGR frame shaped (height, width, 3)")
        return frame

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("GEM-X live engine is closed")


def _percentile(values: Sequence[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * quantile))))
    return float(ordered[index])
