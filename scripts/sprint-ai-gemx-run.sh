#!/usr/bin/env bash
# Native Apple Silicon launcher. GEM-X/CoreML must not run inside Docker.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "GEM-X environment is missing. Run: make setup-gemx" >&2
  exit 1
fi
source "$ROOT/.venv/bin/activate"

python - <<'PY'
from pathlib import Path
import onnxruntime as ort

models = Path("vendor/GEM-X/inputs/onnx")
required = (
    "vitpose.onnx",
    "gem_denoiser.onnx",
    "gem_denoiser_no_imgfeat.onnx",
    "sam3db_backbone.onnx",
)
missing = [name for name in required if not (models / name).is_file()]
if missing:
    raise SystemExit("GEM-X model assets are missing: " + ", ".join(missing))
providers = ort.get_available_providers()
if "CoreMLExecutionProvider" not in providers:
    raise SystemExit("CoreMLExecutionProvider is unavailable; refusing a slow CPU-only live launch")
print("GEM-X provider: CoreMLExecutionProvider")
PY

if [[ ! -d "$ROOT/frontend/node_modules" ]]; then
  echo "Installing frontend dependencies"
  (cd "$ROOT/frontend" && npm ci)
fi

BACKEND_PID=""
FRONTEND_PID=""
cleanup() {
  trap - EXIT INT TERM
  [[ -n "$FRONTEND_PID" ]] && kill "$FRONTEND_PID" 2>/dev/null || true
  [[ -n "$BACKEND_PID" ]] && kill "$BACKEND_PID" 2>/dev/null || true
  wait "$FRONTEND_PID" "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

export NEXT_PUBLIC_BACKEND_URL="${NEXT_PUBLIC_BACKEND_URL:-http://localhost:8000}"
python -m uvicorn app.main:app --app-dir "$ROOT/backend" --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

(cd "$ROOT/frontend" && npm run dev) &
FRONTEND_PID=$!

echo "SPRINT AI GEM-X: http://localhost:3000"
echo "CoreML backend: http://localhost:8000"

while kill -0 "$BACKEND_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null; do
  sleep 1
done
echo "A SPRINT AI process exited; shutting down both services" >&2
exit 1
