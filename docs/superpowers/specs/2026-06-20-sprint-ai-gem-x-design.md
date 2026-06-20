# SPRINT AI GEM-X Design

## Objective

Create an independent copy of SPRINT AI in `/Users/nikita/sprint-ai-gem-x` that
preserves the Next.js product, FastAPI APIs, athlete history, sport analyzers,
rehabilitation workflows, and legacy Streamlit compatibility while replacing
all runtime MediaPipe pose estimation with NVIDIA GEM-X components.

The application must run locally on the user's Apple M4 MacBook Air. Its live
camera must display a smooth skeleton while the full GEM-X temporal model
produces richer 3D motion updates in parallel.

## Isolation and repository creation

- The source repository remains unchanged, including its uncommitted files.
- Product source is copied from the current working tree, not just Git `HEAD`,
  so the new project reflects the currently used application.
- The copy excludes `.git`, virtual environments, `node_modules`, build caches,
  generated artifacts, model caches, uploaded session videos, and SQLite data.
- The new project has its own Git history, README, environment example, model
  setup command, and native macOS development launcher.
- A fresh empty athlete database is created by the application's existing
  initialization path. Personal athlete data is not copied automatically.

## Architecture

The web product remains Next.js plus FastAPI. The backend runs natively on
macOS so ONNX Runtime can use `CoreMLExecutionProvider`; Docker remains an
optional CPU compatibility path and is not the recommended live runtime.

Pose estimation is hidden behind a small backend contract:

```text
Browser camera / uploaded video
        |
        v
GemXPoseBackend
  |-- YOLOX + ByteTrack person detection and tracking
  |-- GEM-X VitPose ONNX 77-keypoint estimation
  |-- canonical SPRINT keypoint adapter
  `-- asynchronous GEM-X temporal 3D worker
        |
        +--> smooth 2D landmarks for overlays and existing metrics
        `--> periodic SOMA 3D pose, root trajectory, and quality metadata
```

Sport analyzers continue consuming named canonical keypoints, which keeps their
metric and coaching logic independent from the model implementation. No sport
analyzer may import GEM-X directly.

## GEM-X integration

GEM-X is integrated as a pinned Git submodule under `vendor/GEM-X`. Its model
weights are downloaded by a setup script from the official NVIDIA Hugging Face
repository and remain outside Git.

`GemXPoseBackend` owns model loading and exposes:

- `process_frame(frame, track_id)` for low-latency 2D inference;
- `process_video(path)` for full offline 2D and 3D analysis;
- `submit_temporal_window(frames, detections)` for asynchronous live 3D;
- `capabilities()` and `health()` for UI/runtime diagnostics;
- `close()` for predictable cleanup.

The backend selects ONNX Runtime providers in this order:

1. `CoreMLExecutionProvider`
2. `CPUExecutionProvider`

PyTorch/MPS may be used only for unsupported post-processing. The normal live
path must not silently switch back to MediaPipe.

## Keypoint compatibility

The adapter converts the 77-point SOMA/VitPose result into the named landmark
schema currently expected by SPRINT AI. It preserves pixel coordinates,
normalized coordinates, confidence, track identity, and source metadata.

Required body landmarks include nose, shoulders, elbows, wrists, hips, knees,
ankles, heels, and foot indices. Additional hands and face points remain
available in a `whole_body` payload for new 3D and fine-motor views.

Missing or low-confidence points are omitted rather than fabricated. Existing
analyzers must therefore continue to degrade gracefully when a joint is hidden.

## Smooth live camera

The browser continues using `getUserMedia`, but frame transport is upgraded to
a persistent WebSocket with bounded backpressure instead of a separate HTTP
request for every frame.

The live path uses two independent cadences:

- The fast lane processes the newest available frame with VitPose ONNX and
  immediately returns 2D landmarks. Old queued frames are dropped so latency
  cannot grow without bound.
- The quality lane keeps a rolling temporal window and runs full GEM-X 3D in a
  background worker. Its latest complete 3D result is attached to subsequent
  live updates without blocking the fast lane.

The frontend renders the camera locally and draws returned landmarks using
`requestAnimationFrame`. Short inference gaps are bridged with confidence-aware
interpolation and a short decay; stale poses disappear instead of freezing.

Frame resolution and inference cadence are adaptive. The runtime starts with a
quality-oriented profile, measures actual M4 latency, and reduces input size or
submission cadence only when necessary to preserve a responsive skeleton. The
UI reports measured inference FPS, render FPS, backend provider, queue depth,
pose confidence, and 3D result age.

## Uploaded video analysis

Uploaded swimming, running, cycling, dryland, and rehabilitation videos use the
full GEM-X ONNX pipeline. The resulting canonical keypoint sequence feeds the
existing sport analyzers, while SOMA 3D output is stored as an additional
artifact and exposed through the API.

The existing session and athlete persistence path remains authoritative. GEM-X
metadata is added to analysis results without creating another database.

## User interface

The existing Next.js routes and visual design are preserved. Product-visible
changes are limited to:

- GEM-X/CoreML engine status;
- 2D/3D view selection where 3D is available;
- live performance and pose-quality diagnostics;
- explicit setup/error guidance when models or CoreML are unavailable.

All new visible copy follows the existing English/Ukrainian localization
pattern. The legacy Streamlit shell remains launchable but is not the primary
live workflow.

## Failure handling

- Missing models produce a setup error with the exact local setup command.
- Unavailable CoreML is visible in health output; CPU fallback is explicit.
- Detector loss returns `pose_detected: false` and does not reuse stale joints.
- The frame queue is bounded and newest-frame biased.
- A failed 3D worker does not stop the fast 2D lane; its error and last-success
  age are exposed to the frontend.
- Sessions retain the existing TTL and cleanup behavior.

## MediaPipe removal invariant

The new repository removes MediaPipe from direct and backend requirements.
Runtime source under `backend/`, `video_analysis/`, `pages/`, and `app.py` must
contain no MediaPipe imports or detector construction. A repository test
enforces this invariant. Historical documentation may mention the migration,
but executable paths may not use MediaPipe as a fallback.

## Testing and verification

Verification covers the complete copied product and the new engine:

1. Unit tests for SOMA-to-canonical mapping, confidence handling, interpolation,
   provider selection, bounded queues, and engine health.
2. Contract tests proving existing sport analyzers accept GEM-X keypoints.
3. API tests for uploaded video, live WebSocket sessions, cleanup, and errors.
4. Existing Python unit suite and frontend test suite.
5. Ruff, Black, isort, mypy, frontend lint/typecheck, and production build.
6. A real official GEM-X model load on the M4 with CoreML provider evidence.
7. Browser QA of upload, live camera, smooth overlay, session save, history,
   and 3D update behavior.
8. A repeatable benchmark reporting 2D inference FPS, rendered FPS, dropped
   frames, p50/p95 latency, memory use, and 3D refresh interval.
9. A source scan proving MediaPipe is absent from executable runtime paths.

Completion requires actual local runtime evidence. Passing mocked tests alone
is not sufficient.

## Delivery boundary

The project is complete when the independent repository launches locally,
preserves the original product workflows, uses GEM-X rather than MediaPipe for
all pose estimation, analyzes uploaded videos, shows a responsive live skeleton,
produces asynchronous 3D motion updates, persists sessions through the existing
database path, and passes the verification suite above on the user's M4 Mac.
