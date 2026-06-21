from pathlib import Path

import numpy as np

from video_analysis.gemx_engine.vendor import _CoreMLSafeDetector, _existing_path


def test_detector_falls_back_to_cpu_after_coreml_zero_shape_failure() -> None:
    calls = []

    class CoreMLDetector:
        def detect(self, frame):
            calls.append("coreml")
            raise RuntimeError("CoreML EP dynamic shape has zero elements")

    class CPUDetector:
        def detect(self, frame):
            calls.append("cpu")
            return np.empty((0, 4)), np.empty((0,))

    detector = _CoreMLSafeDetector(CoreMLDetector(), CPUDetector)
    detector.detect(np.zeros((10, 10, 3), dtype=np.uint8))
    detector.detect(np.zeros((10, 10, 3), dtype=np.uint8))

    assert calls == ["coreml", "cpu", "cpu"]


def test_existing_path_omits_missing_optional_render(tmp_path: Path) -> None:
    missing = tmp_path / "not-rendered.mp4"

    assert _existing_path(missing) is None
    missing.touch()
    assert _existing_path(missing) == missing
