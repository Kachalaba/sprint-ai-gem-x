import os

import numpy as np
import pytest

from video_analysis.gemx_engine.backend import GemXPoseBackend


@pytest.mark.skipif(
    os.getenv("RUN_GEMX_INTEGRATION") != "1",
    reason="set RUN_GEMX_INTEGRATION=1 after installing official GEM-X assets",
)
def test_real_gemx_model_loads_with_coreml() -> None:
    backend = GemXPoseBackend()
    frame = np.zeros((480, 640, 3), dtype=np.uint8)

    backend.process_frame(frame)
    health = backend.health()

    assert health.models_ready is True
    assert health.provider == "CoreMLExecutionProvider"
