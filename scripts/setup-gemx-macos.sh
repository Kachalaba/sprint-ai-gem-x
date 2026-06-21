#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GEMX_DIR="$ROOT_DIR/vendor/GEM-X"

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "SPRINT AI GEM-X requires an Apple Silicon Mac (arm64)." >&2
  exit 1
fi

if [[ ! -f "$GEMX_DIR/scripts/setup_mac.sh" ]]; then
  echo "GEM-X submodule is missing. Run: git submodule update --init --recursive" >&2
  exit 1
fi

echo "[1/4] Installing the official GEM-X Apple Silicon runtime"
(
  cd "$GEMX_DIR"
  bash scripts/setup_mac.sh --no-ramdisk
)

GEMX_PYTHON="$GEMX_DIR/.venv/bin/python"
if [[ ! -x "$GEMX_PYTHON" ]]; then
  echo "GEM-X setup did not create $GEMX_PYTHON" >&2
  exit 1
fi

echo "[2/4] Installing SPRINT AI into the GEM-X environment"
uv pip install --python "$GEMX_PYTHON" -r "$ROOT_DIR/backend/requirements.txt"
uv pip install --python "$GEMX_PYTHON" -e "$ROOT_DIR"

echo "[3/4] Downloading official GEM-X ONNX assets"
(
  cd "$GEMX_DIR"
  "$GEMX_PYTHON" -c \
    "from gem.utils.hf_utils import download_all_onnx, download_checkpoint, download_soma_data; download_all_onnx(); download_checkpoint(); download_soma_data()"
)

"$GEMX_PYTHON" "$ROOT_DIR/scripts/convert-gemx-fp16.py" "$GEMX_DIR"

if [[ -e "$ROOT_DIR/.venv" && ! -L "$ROOT_DIR/.venv" ]]; then
  echo "Refusing to replace the existing non-symlink $ROOT_DIR/.venv" >&2
  exit 1
fi
ln -sfn "$GEMX_DIR/.venv" "$ROOT_DIR/.venv"

echo "[4/4] Verifying ONNX Runtime CoreML acceleration"
"$GEMX_PYTHON" - <<'PY'
import onnxruntime as ort

providers = ort.get_available_providers()
print("ONNX Runtime providers:", providers)
if "CoreMLExecutionProvider" not in providers:
    raise SystemExit(
        "CoreMLExecutionProvider is unavailable; reinstall onnxruntime in the GEM-X environment"
    )
PY

echo "SPRINT AI GEM-X setup complete. Activate it with: source .venv/bin/activate"
