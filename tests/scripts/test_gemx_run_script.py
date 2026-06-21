"""Native macOS launcher contract for the CoreML GEM-X product."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "sprint-ai-gemx-run.sh"


def test_launcher_is_native_validates_coreml_and_manages_both_processes() -> None:
    source = SCRIPT.read_text()

    assert 'source "$ROOT/.venv/bin/activate"' in source
    assert "CoreMLExecutionProvider" in source
    assert "GEM-X model assets are missing" in source
    assert "uvicorn app.main:app" in source
    assert '--app-dir "$ROOT/backend"' in source
    assert "--port 8000" in source
    assert "npm run dev" in source
    assert "NEXT_PUBLIC_BACKEND_URL" in source
    assert "BACKEND_PID" in source and "FRONTEND_PID" in source
    assert "trap cleanup EXIT INT TERM" in source
    assert "docker compose up" not in source
