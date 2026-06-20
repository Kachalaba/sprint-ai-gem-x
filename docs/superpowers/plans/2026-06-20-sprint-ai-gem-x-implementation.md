# SPRINT AI GEM-X Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an independent, locally runnable copy of SPRINT AI that replaces every MediaPipe pose runtime with NVIDIA GEM-X, including a smooth CoreML-accelerated live skeleton and asynchronous 3D motion updates.

**Architecture:** Preserve the Next.js/FastAPI product and canonical sport analyzers. Add a focused `gemx_engine` package that wraps NVIDIA's ONNX/CoreML detector, 77-point pose estimator, temporal 3D pipeline, keypoint mapping, live queue, and diagnostics; all product services consume its stable contracts. Run the backend natively on macOS and keep the live 2D lane independent from the slower rolling-window 3D lane.

**Tech Stack:** Python 3.12, FastAPI, OpenCV, ONNX Runtime CoreML, NVIDIA GEM-X/VitPose/YOLOX/ByteTrack/SOMA, Next.js 16, React 19, TypeScript, WebSocket, pytest, Vitest.

---

### Task 1: Copy and isolate the current product

**Files:**
- Create: all product files copied from `/Users/nikita/advanced-swimming-training-bot-with-ai-features`
- Preserve: `docs/superpowers/specs/2026-06-20-sprint-ai-gem-x-design.md`
- Preserve: `docs/superpowers/plans/2026-06-20-sprint-ai-gem-x-implementation.md`
- Modify: `.gitignore`

- [ ] **Step 1: Copy the current working tree without personal/generated state**

Run:

```bash
rsync -a \
  --exclude='.git/' --exclude='.venv/' --exclude='venv/' \
  --exclude='node_modules/' --exclude='.next/' --exclude='__pycache__/' \
  --exclude='.pytest_cache/' --exclude='.mypy_cache/' --exclude='.ruff_cache/' \
  --exclude='data/*.db' --exclude='data/session-videos/' \
  --exclude='data/session-artifacts/' --exclude='outputs/' \
  /Users/nikita/advanced-swimming-training-bot-with-ai-features/ \
  /Users/nikita/sprint-ai-gem-x/
```

Expected: product files appear in the target while its existing `.git` and design documents remain intact.

- [ ] **Step 2: Extend generated/model exclusions**

Append these exact entries to `.gitignore` if missing:

```gitignore
vendor/GEM-X/inputs/pretrained/
vendor/GEM-X/inputs/onnx/
models/gem-x/
benchmarks/results/
data/*.db
```

- [ ] **Step 3: Verify repository isolation**

Run:

```bash
test "$(git rev-parse --show-toplevel)" = "/Users/nikita/sprint-ai-gem-x"
test ! -e data/athletes.db
git status --short
```

Expected: the first two commands succeed and Git lists only copied project source plus `.gitignore` changes.

- [ ] **Step 4: Commit the isolated baseline**

```bash
git add .
git commit -m "chore: copy SPRINT AI product baseline"
```

### Task 2: Vendor GEM-X and define native macOS setup

**Files:**
- Create: `.gitmodules`
- Create: `vendor/GEM-X` (Git submodule)
- Create: `scripts/setup-gemx-macos.sh`
- Modify: `backend/requirements.txt`
- Modify: `requirements.txt`
- Test: `tests/scripts/test_setup_gemx_macos.py`

- [ ] **Step 1: Write a failing setup-script contract test**

```python
from pathlib import Path


def test_gemx_setup_targets_apple_coreml() -> None:
    script = Path("scripts/setup-gemx-macos.sh").read_text()
    assert "scripts/setup_mac.sh" in script
    assert "CoreMLExecutionProvider" in script
    assert "download_all_onnx" in script
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `pytest tests/scripts/test_setup_gemx_macos.py -v`

Expected: FAIL because `scripts/setup-gemx-macos.sh` does not exist.

- [ ] **Step 3: Add the official pinned submodule**

Run:

```bash
git submodule add https://github.com/NVlabs/GEM-X.git vendor/GEM-X
git -C vendor/GEM-X checkout main
git submodule status
```

Expected: one pinned GEM-X commit is listed.

- [ ] **Step 4: Create the macOS setup script**

The script must use `set -euo pipefail`, require `arm64`, run GEM-X's official
`scripts/setup_mac.sh`, download all ONNX assets with
`from gem.utils.hf_utils import download_all_onnx`, and verify that
`CoreMLExecutionProvider` appears in `onnxruntime.get_available_providers()`.

- [ ] **Step 5: Replace MediaPipe dependencies**

Remove every `mediapipe` requirement. Add direct runtime requirements:

```text
onnxruntime>=1.20,<2
huggingface-hub>=0.30,<1
websockets>=15,<16
```

- [ ] **Step 6: Run and commit the setup contract**

Run: `pytest tests/scripts/test_setup_gemx_macos.py -v`

Expected: PASS.

```bash
git add .gitmodules vendor/GEM-X scripts/setup-gemx-macos.sh \
  backend/requirements.txt requirements.txt tests/scripts/test_setup_gemx_macos.py
git commit -m "build: add GEM-X Apple Silicon runtime"
```

### Task 3: Build the engine contracts and SOMA keypoint adapter

**Files:**
- Create: `video_analysis/gemx_engine/__init__.py`
- Create: `video_analysis/gemx_engine/types.py`
- Create: `video_analysis/gemx_engine/keypoints.py`
- Create: `video_analysis/gemx_engine/providers.py`
- Test: `tests/unit/test_gemx_keypoints.py`
- Test: `tests/unit/test_gemx_providers.py`

- [ ] **Step 1: Write failing mapping and provider tests**

```python
import numpy as np

from video_analysis.gemx_engine.keypoints import soma77_to_canonical
from video_analysis.gemx_engine.providers import choose_providers


def test_soma_mapping_keeps_coordinates_confidence_and_whole_body() -> None:
    points = np.zeros((77, 3), dtype=np.float32)
    points[12] = [320.0, 120.0, 0.92]
    result = soma77_to_canonical(points, width=640, height=480, threshold=0.5)
    assert result.canonical["left_shoulder"].x == 320.0
    assert result.canonical["left_shoulder"].normalized_x == 0.5
    assert result.canonical["left_shoulder"].confidence == 0.92
    assert len(result.whole_body) == 1


def test_provider_order_prefers_coreml() -> None:
    assert choose_providers(["CPUExecutionProvider", "CoreMLExecutionProvider"]) == [
        "CoreMLExecutionProvider",
        "CPUExecutionProvider",
    ]
```

- [ ] **Step 2: Verify the focused tests fail**

Run: `pytest tests/unit/test_gemx_keypoints.py tests/unit/test_gemx_providers.py -v`

Expected: FAIL with missing `video_analysis.gemx_engine`.

- [ ] **Step 3: Implement focused immutable types**

Define frozen dataclasses `GemXLandmark`, `GemXFramePose`, `GemX3DMotion`, and
`GemXHealth`. `GemXFramePose` contains `canonical`, `whole_body`, `track_id`,
`inference_ms`, `provider`, and `detected`; `GemXHealth` contains `ready`,
`provider`, `models_ready`, `last_error`, and `model_version`.

- [ ] **Step 4: Implement the explicit 77-point mapping**

Use one constant dictionary from GEM-X joint index to existing SPRINT landmark
name. Reject arrays not shaped `(77, 3)`, omit confidence below threshold, and
compute normalized coordinates using guarded positive width/height.

- [ ] **Step 5: Implement provider selection**

`choose_providers(available)` returns CoreML then CPU, CPU alone when CoreML is
absent, and raises `RuntimeError("No supported ONNX Runtime provider")` when
neither is present.

- [ ] **Step 6: Run tests and commit**

Run: `pytest tests/unit/test_gemx_keypoints.py tests/unit/test_gemx_providers.py -v`

Expected: PASS.

```bash
git add video_analysis/gemx_engine tests/unit/test_gemx_keypoints.py \
  tests/unit/test_gemx_providers.py
git commit -m "feat: add GEM-X pose contracts and keypoint mapping"
```

### Task 4: Implement the official GEM-X ONNX adapter

**Files:**
- Create: `video_analysis/gemx_engine/backend.py`
- Create: `video_analysis/gemx_engine/vendor.py`
- Modify: `video_analysis/analyzer_factory.py`
- Test: `tests/unit/test_gemx_backend.py`
- Test: `tests/integration/test_gemx_real_model.py`

- [ ] **Step 1: Write failing backend lifecycle tests with injected vendor runtime**

Test that one runtime instance is lazily loaded, `process_frame()` maps the
returned `(77, 3)` array, `health()` reports the active provider, inference
errors update `last_error`, and `close()` releases runtime resources.

- [ ] **Step 2: Run the lifecycle tests and verify failure**

Run: `pytest tests/unit/test_gemx_backend.py -v`

Expected: FAIL because `GemXPoseBackend` is missing.

- [ ] **Step 3: Implement vendor path/bootstrap isolation**

`vendor.py` resolves `vendor/GEM-X`, adds it to `sys.path` exactly once, checks
the ONNX assets, and wraps the official YOLOX/ByteTrack/VitPose and full
`demo_soma_onnx.py` pipeline behind `infer_frame()` and `infer_video()` methods.
No product module imports vendor internals outside this file.

- [ ] **Step 4: Implement `GemXPoseBackend`**

Use dependency injection for tests, a process-wide cached runtime, a lock only
around non-thread-safe model calls, monotonic latency timing, and explicit
health output. `process_frame()` returns a `GemXFramePose`; `process_video()`
returns canonical frame poses plus the official SOMA 3D artifact paths.

- [ ] **Step 5: Route factory creation through GEM-X**

Add `get_gemx_pose_backend()` to `analyzer_factory.py`; pages and services must
request this factory instead of constructing a model directly.

- [ ] **Step 6: Run unit tests, then the opt-in real model test**

Run:

```bash
pytest tests/unit/test_gemx_backend.py -v
RUN_GEMX_INTEGRATION=1 pytest tests/integration/test_gemx_real_model.py -v
```

Expected: unit PASS; integration PASS after official assets are installed and
report `CoreMLExecutionProvider` on the M4.

- [ ] **Step 7: Commit**

```bash
git add video_analysis/gemx_engine video_analysis/analyzer_factory.py \
  tests/unit/test_gemx_backend.py tests/integration/test_gemx_real_model.py
git commit -m "feat: run GEM-X ONNX inference through CoreML"
```

### Task 5: Remove MediaPipe and migrate every pose consumer

**Files:**
- Modify: `video_analysis/base_analyzer.py`
- Modify: `video_analysis/biomechanics_analyzer.py`
- Modify: `video_analysis/biomechanics_visualizer.py`
- Modify: `video_analysis/swimming_pose_analyzer.py`
- Modify: `backend/app/services/running.py`
- Modify: `backend/app/services/rehabilitation.py`
- Modify: remaining runtime files found by the invariant scan
- Test: `tests/unit/test_no_mediapipe_runtime.py`
- Test: existing `tests/unit/`

- [ ] **Step 1: Write a failing repository invariant test**

Walk `backend`, `video_analysis`, `pages`, and `app.py`; inspect Python source
and fail on case-insensitive `import mediapipe`, `from mediapipe`, or
`solutions.pose`. Also assert requirements files contain no `mediapipe` line.

- [ ] **Step 2: Verify the invariant fails on existing runtime files**

Run: `pytest tests/unit/test_no_mediapipe_runtime.py -v`

Expected: FAIL and list the existing MediaPipe paths.

- [ ] **Step 3: Replace cached detector helpers**

Remove `get_pose_detector()` and MediaPipe locks from `base_analyzer.py`.
Consumers obtain the cached `GemXPoseBackend` factory and convert its immutable
landmarks to the dictionaries already accepted by `BaseAnalyzer._get_point()`.

- [ ] **Step 4: Migrate visualizer and swimming rotation flow**

Keep underwater enhancement, rotation compensation, EMA, drawing, and metric
logic. Replace only detector calls; for each candidate rotation run GEM-X 2D,
select by mean confidence, and rotate canonical points back to source pixels.

- [ ] **Step 5: Migrate running and rehabilitation services**

Preserve YOLO crop/tracking behavior only where it adds sport-specific value,
but obtain landmarks exclusively from GEM-X. Do not instantiate a second
detector when GEM-X already returns tracking.

- [ ] **Step 6: Run invariant and full unit suite**

Run:

```bash
pytest tests/unit/test_no_mediapipe_runtime.py -v
pytest tests/unit/ -v
rg -n -i "import mediapipe|from mediapipe|solutions\.pose" \
  backend video_analysis pages app.py
```

Expected: tests PASS and `rg` returns no executable matches.

- [ ] **Step 7: Commit**

```bash
git add backend video_analysis pages app.py requirements.txt \
  tests/unit/test_no_mediapipe_runtime.py
git commit -m "refactor: replace MediaPipe runtime with GEM-X"
```

### Task 6: Build the bounded two-lane live engine

**Files:**
- Create: `video_analysis/gemx_engine/live.py`
- Test: `tests/unit/test_gemx_live_engine.py`
- Modify: `backend/app/services/rehabilitation.py`

- [ ] **Step 1: Write failing concurrency tests**

Use fake fast and temporal inference functions. Assert that a queue of size one
drops an old pending frame, fast results return without waiting for temporal
work, one 3D job runs at a time, last successful 3D output is attached, failures
are reported without stopping 2D, and `close()` joins workers.

- [ ] **Step 2: Verify failure**

Run: `pytest tests/unit/test_gemx_live_engine.py -v`

Expected: FAIL because `GemXLiveEngine` is missing.

- [ ] **Step 3: Implement newest-frame-biased fast lane**

Use a one-item `queue.Queue`. On submit, replace an existing pending item rather
than blocking. Record received, processed, and dropped counters plus p50/p95
latency samples.

- [ ] **Step 4: Implement rolling temporal quality lane**

Maintain a bounded deque of 120 frames/detections. Trigger one background 3D
job at a configured stride, never overlap jobs, and atomically publish the
latest result, timestamp, or error.

- [ ] **Step 5: Integrate session ownership and cleanup**

Each live rehab session owns lightweight state but shares cached model weights.
TTL deletion and explicit DELETE close its queues/workers.

- [ ] **Step 6: Run tests and commit**

Run: `pytest tests/unit/test_gemx_live_engine.py tests/unit/test_rehabilitation_service.py -v`

Expected: PASS.

```bash
git add video_analysis/gemx_engine/live.py backend/app/services/rehabilitation.py \
  tests/unit/test_gemx_live_engine.py
git commit -m "feat: add smooth two-lane GEM-X live processing"
```

### Task 7: Add live WebSocket and engine health APIs

**Files:**
- Modify: `backend/app/api/rehabilitation.py`
- Create: `backend/app/api/engine.py`
- Modify: `backend/app/main.py`
- Test: `tests/unit/test_rehabilitation_websocket.py`
- Test: `tests/unit/test_engine_api.py`

- [ ] **Step 1: Write failing API tests**

Test `GET /api/engine/health` fields and a WebSocket session that accepts binary
JPEG plus JSON control messages (`calibrate`, `close`) and returns sequence,
landmarks, performance, `motion_3d`, and `motion_3d_age_ms`.

- [ ] **Step 2: Verify API tests fail**

Run: `pytest tests/unit/test_engine_api.py tests/unit/test_rehabilitation_websocket.py -v`

Expected: FAIL with missing routes.

- [ ] **Step 3: Implement health route and WebSocket protocol**

Decode binary frames with OpenCV, submit only the newest frame, send JSON pose
updates, reject invalid payloads with structured errors, and always close the
registry session in `finally` after disconnect.

- [ ] **Step 4: Run tests and commit**

Run: `pytest tests/unit/test_engine_api.py tests/unit/test_rehabilitation_websocket.py -v`

Expected: PASS.

```bash
git add backend/app/api backend/app/main.py tests/unit/test_engine_api.py \
  tests/unit/test_rehabilitation_websocket.py
git commit -m "feat: stream GEM-X live poses over WebSocket"
```

### Task 8: Upgrade the live frontend for smooth rendering

**Files:**
- Create: `frontend/lib/gemxLive.ts`
- Create: `frontend/lib/poseInterpolation.ts`
- Modify: `frontend/components/rehabilitation/LiveRehabWorkspace.tsx`
- Modify: `frontend/components/rehabilitation/PostureOverlay.tsx`
- Modify: `frontend/lib/rehabilitation.ts`
- Modify: `frontend/lib/rehabCopy.ts`
- Test: `frontend/lib/poseInterpolation.test.ts`
- Test: `frontend/components/rehabilitation/LiveRehabWorkspace.test.tsx`

- [ ] **Step 1: Write failing interpolation and socket lifecycle tests**

Assert interpolation is confidence-aware, poses expire after the stale timeout,
socket reconnect does not reacquire the camera, frame submission respects
backpressure, and unmount closes camera/socket/animation frame.

- [ ] **Step 2: Run focused frontend tests and verify failure**

Run: `cd frontend && npm test -- poseInterpolation LiveRehabWorkspace`

Expected: FAIL with missing modules/behavior.

- [ ] **Step 3: Implement typed WebSocket client**

Expose connection state, one-in-flight frame transport, binary JPEG submission,
control messages, typed pose updates, and deterministic close behavior.

- [ ] **Step 4: Implement requestAnimationFrame overlay interpolation**

Render the camera video independently from inference. Interpolate between the
last two confident server poses, apply a short decay when updates pause, and
clear all landmarks after the stale threshold.

- [ ] **Step 5: Add visible diagnostics and localized copy**

Show CoreML/CPU provider, inference FPS, render FPS, p95 latency, dropped frames,
3D result age, and engine errors using both English and Ukrainian copy entries.

- [ ] **Step 6: Run tests, lint, and commit**

Run:

```bash
cd frontend
npm test -- poseInterpolation LiveRehabWorkspace
npm run lint
npx tsc --noEmit
```

Expected: all PASS.

```bash
git add frontend
git commit -m "feat: render smooth GEM-X live skeleton"
```

### Task 9: Route all uploaded sport videos through full GEM-X 3D

**Files:**
- Modify: backend sport service modules under `backend/app/services/`
- Modify: `video_analysis/service_layer.py`
- Modify: result schemas in `backend/app/schemas/`
- Modify: `frontend/lib/swimming.ts` and corresponding sport clients
- Test: `tests/integration/test_gemx_sport_pipelines.py`

- [ ] **Step 1: Write failing parameterized sport contract tests**

For swimming, running, cycling, dryland, and rehabilitation, inject a fake
`GemXPoseBackend.process_video()` result and assert each service consumes the
canonical sequence, preserves existing result fields, and adds `engine`,
`motion_3d`, and artifact metadata.

- [ ] **Step 2: Verify contract tests fail**

Run: `pytest tests/integration/test_gemx_sport_pipelines.py -v`

Expected: FAIL because pipelines still own pose extraction.

- [ ] **Step 3: Centralize uploaded-video pose extraction**

Call `process_video()` exactly once per analysis job and pass its canonical
sequence into the selected analyzer. Persist official SOMA outputs under the
existing session artifact directory and return relative artifact identifiers.

- [ ] **Step 4: Extend API and frontend types without breaking old metrics**

Add a typed engine metadata block while retaining all existing sport-specific
fields and history records.

- [ ] **Step 5: Run integration tests and commit**

Run: `pytest tests/integration/test_gemx_sport_pipelines.py -v`

Expected: PASS for all five workflows.

```bash
git add backend video_analysis frontend tests/integration/test_gemx_sport_pipelines.py
git commit -m "feat: analyze every sport video with GEM-X 3D"
```

### Task 10: Add native launch, diagnostics, and operator documentation

**Files:**
- Create: `scripts/sprint-ai-gemx-run.sh`
- Create: `scripts/benchmark-gemx-live.py`
- Modify: `README.md`
- Modify: `.env.example`
- Modify: `Makefile`
- Modify: `docker-compose.yml`
- Test: `tests/scripts/test_gemx_run_script.py`

- [ ] **Step 1: Write failing launcher contract test**

Assert the launcher activates `.venv`, verifies ONNX/CoreML and assets, starts
FastAPI natively on 8000, starts Next.js on 3000, handles signals, and never
starts the backend inside Docker.

- [ ] **Step 2: Implement launcher and benchmark**

The benchmark opens a chosen camera, records 2D inference/render FPS, dropped
frames, p50/p95 latency, RSS, provider, and 3D refresh interval, then writes a
timestamped JSON file under `benchmarks/results/`.

- [ ] **Step 3: Update documentation and commands**

Document `make setup-gemx`, `make dev-gemx`, `make benchmark-gemx`, model disk
use, camera permission, CoreML verification, CPU fallback warning, and the fact
that Docker is compatibility-only.

- [ ] **Step 4: Run tests and shell validation**

Run:

```bash
pytest tests/scripts/test_gemx_run_script.py -v
bash -n scripts/setup-gemx-macos.sh scripts/sprint-ai-gemx-run.sh
```

Expected: PASS and no shell syntax output.

- [ ] **Step 5: Commit**

```bash
git add scripts README.md .env.example Makefile docker-compose.yml tests/scripts
git commit -m "docs: add native GEM-X setup and benchmark workflow"
```

### Task 11: Run the full static and automated verification gates

**Files:**
- Modify: only files required to fix failures caused by this migration

- [ ] **Step 1: Run Python formatting and static analysis**

Run:

```bash
ruff check .
black --check .
isort --check-only .
mypy video_analysis --ignore-missing-imports
```

Expected: all exit 0.

- [ ] **Step 2: Run complete Python tests**

Run: `pytest tests/ -v --cov=video_analysis --cov-report=term-missing`

Expected: all applicable tests PASS; skips require explicit documented platform reasons.

- [ ] **Step 3: Run complete frontend gates**

Run:

```bash
cd frontend
npm test
npm run lint
npx tsc --noEmit
npm run build
```

Expected: all exit 0.

- [ ] **Step 4: Re-run the MediaPipe invariant**

Run:

```bash
rg -n -i "import mediapipe|from mediapipe|solutions\.pose" \
  backend video_analysis pages app.py && exit 1 || exit 0
```

Expected: exit 0 with no matches.

- [ ] **Step 5: Commit verification-only repairs**

```bash
git add .
git commit -m "test: complete GEM-X migration verification"
```

### Task 12: Verify the real M4 runtime and browser workflows

**Files:**
- Create: `docs/verification/2026-06-20-m4-gemx-results.md`
- Create: generated benchmark JSON under ignored `benchmarks/results/`

- [ ] **Step 1: Install official assets and prove CoreML model load**

Run:

```bash
bash scripts/setup-gemx-macos.sh
source .venv/bin/activate
RUN_GEMX_INTEGRATION=1 pytest tests/integration/test_gemx_real_model.py -v
```

Expected: PASS and provider evidence contains `CoreMLExecutionProvider`.

- [ ] **Step 2: Start the native application**

Run: `bash scripts/sprint-ai-gemx-run.sh`

Expected: healthy backend on 8000 and Next.js frontend on 3000.

- [ ] **Step 3: Perform browser-visible workflow QA**

Verify dashboard navigation, one uploaded sport video, live camera startup,
smooth overlay, diagnostics, 3D updates, live save, history display, and cleanup
after leaving the page. Capture exact observed results in the verification doc.

- [ ] **Step 4: Run and record the live benchmark**

Run: `python scripts/benchmark-gemx-live.py --duration 60 --camera 0`

Expected: JSON contains provider, 2D inference/render FPS, dropped frames,
p50/p95 latency, RSS, and at least one successful 3D refresh.

- [ ] **Step 5: Audit every design requirement against evidence**

In the verification document, map isolation, product parity, no MediaPipe,
uploaded videos, smooth live skeleton, GEM-X 3D, persistence, CoreML, tests,
build, browser QA, and benchmark to exact commands/files/results. Any missing or
indirect evidence remains incomplete and must be fixed before completion.

- [ ] **Step 6: Commit the evidence**

```bash
git add docs/verification/2026-06-20-m4-gemx-results.md
git commit -m "docs: record verified M4 GEM-X runtime"
```
