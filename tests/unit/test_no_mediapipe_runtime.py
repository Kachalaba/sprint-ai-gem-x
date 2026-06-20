from pathlib import Path

import pytest


RUNTIME_ROOTS = (Path("backend"), Path("video_analysis"), Path("pages"))
FORBIDDEN_SOURCE = (
    "import mediapipe",
    "from mediapipe",
    "solutions.pose",
    "get_pose_detector",
    "get_pose_processing_lock",
)
REQUIREMENT_FILES = (
    Path("requirements.txt"),
    Path("backend/requirements.txt"),
    Path("video_analysis/requirements.txt"),
)


def _runtime_python_files():
    yield Path("app.py")
    for root in RUNTIME_ROOTS:
        yield from root.rglob("*.py")


@pytest.mark.parametrize("path", list(_runtime_python_files()), ids=str)
def test_runtime_source_does_not_use_mediapipe(path: Path) -> None:
    source = path.read_text(encoding="utf-8").lower()
    matches = [token for token in FORBIDDEN_SOURCE if token in source]
    assert not matches, f"{path} still contains {matches}"


@pytest.mark.parametrize("path", REQUIREMENT_FILES, ids=str)
def test_requirements_do_not_install_mediapipe(path: Path) -> None:
    dependencies = [
        line.strip().lower()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert not any(line.startswith("mediapipe") for line in dependencies)
