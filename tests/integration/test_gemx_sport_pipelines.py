"""Cross-sport contract: every uploaded workflow includes full GEM-X 3D."""

from __future__ import annotations

import inspect

from backend.app.services import cycling, dryland, rehabilitation, running, swimming


def test_every_uploaded_sport_pipeline_calls_gemx_and_returns_engine_metadata() -> None:
    pipelines = (
        running.analyze_running_video,
        cycling.analyze_cycling_video,
        dryland.analyze_dryland_video,
        swimming.analyze_swimming_video,
        rehabilitation.analyze_rehabilitation_video,
    )

    for pipeline in pipelines:
        source = inspect.getsource(pipeline)
        assert "analyze_uploaded_video" in source or "gemx_provider(" in source
        assert '"engine"' in source
        assert '"motion_3d"' in source
