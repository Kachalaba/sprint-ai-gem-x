#!/usr/bin/env python3
"""Measure the real newest-frame GEM-X camera path on this Mac."""

from __future__ import annotations

import argparse
import json
import platform
import resource
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from video_analysis.gemx_engine.factory import get_gemx_pose_backend  # noqa: E402
from video_analysis.gemx_engine.live import GemXLiveEngine, GemXTemporalWindowProcessor  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--duration", type=float, default=20.0)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--no-3d", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "benchmarks" / "results")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    capture = cv2.VideoCapture(args.camera, cv2.CAP_AVFOUNDATION)
    capture.set(cv2.CAP_PROP_FPS, args.fps)
    if not capture.isOpened():
        raise SystemExit(f"Could not open camera {args.camera}; allow camera access in macOS Settings")

    backend = get_gemx_pose_backend()
    ok, warmup_frame = capture.read()
    if not ok:
        raise SystemExit("Camera opened but did not return a warm-up frame")
    print("Warming GEM-X/CoreML before timing...")
    warmup_started = time.perf_counter()
    warmup_pose = backend.process_frame(warmup_frame)
    warmup_seconds = time.perf_counter() - warmup_started

    temporal = None if args.no_3d else GemXTemporalWindowProcessor(backend, fps=args.fps)
    engine = GemXLiveEngine(
        backend,
        temporal_inference=temporal,
        queue_size=1,
        temporal_window=120,
        temporal_stride=30,
        minimum_temporal_frames=30,
    )
    started = time.monotonic()
    captured = rendered = last_sequence = 0
    render_seconds = 0.0
    first_3d_at = None
    timed_elapsed = 0.0

    try:
        while time.monotonic() - started < args.duration:
            ok, frame = capture.read()
            if not ok:
                continue
            captured += 1
            engine.submit_frame(frame)
            snapshot = engine.snapshot()
            if snapshot.sequence != last_sequence and snapshot.pose is not None:
                render_started = time.perf_counter()
                canvas = frame.copy()
                for landmark in snapshot.pose.canonical.values():
                    cv2.circle(canvas, (round(landmark.x), round(landmark.y)), 3, (0, 255, 180), -1)
                render_seconds += time.perf_counter() - render_started
                rendered += 1
                last_sequence = snapshot.sequence
            if snapshot.motion_3d is not None and first_3d_at is None:
                first_3d_at = time.monotonic() - started
        timed_elapsed = time.monotonic() - started
    finally:
        capture.release()
        target_sequence = max(1, engine.snapshot().stats.received_frames - engine.snapshot().stats.dropped_frames)
        engine.wait_for_sequence(target_sequence, timeout=10.0)
        snapshot = engine.snapshot()
        engine.close()

    elapsed = max(0.001, timed_elapsed)
    stats = snapshot.stats
    health = backend.health()
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "machine": platform.platform(),
        "camera": args.camera,
        "duration_seconds": round(elapsed, 3),
        "provider": health.provider,
        "models_ready": health.models_ready,
        "warmup_seconds": round(warmup_seconds, 3),
        "warmup_detected": warmup_pose.detected,
        "capture_fps": round(captured / elapsed, 2),
        "inference_fps": round(stats.inference_fps, 2),
        "render_fps": round(rendered / elapsed, 2),
        "render_cpu_ms_average": round((render_seconds / max(1, rendered)) * 1000, 3),
        "latency_p50_ms": round(stats.latency_p50_ms, 2),
        "latency_p95_ms": round(stats.latency_p95_ms, 2),
        "received_frames": stats.received_frames,
        "processed_frames": stats.processed_frames,
        "dropped_frames": stats.dropped_frames,
        "drop_rate_pct": round(100 * stats.dropped_frames / max(1, stats.received_frames), 2),
        "rss_peak_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024), 1),
        "temporal_3d_enabled": not args.no_3d,
        "temporal_3d_first_refresh_seconds": round(first_3d_at, 3) if first_3d_at else None,
        "temporal_3d_age_ms": snapshot.motion_3d_age_ms,
        "temporal_3d_error": snapshot.temporal_error,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / f"gemx-live-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    print(f"Saved: {output}")
    backend.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
