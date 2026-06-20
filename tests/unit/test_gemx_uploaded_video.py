from pathlib import Path

import numpy as np

from video_analysis.gemx_engine.backend import GemXVideoAnalysis
from video_analysis.gemx_engine.keypoints import soma77_to_canonical
from video_analysis.gemx_engine.types import GemX3DMotion
from video_analysis.gemx_engine.video import analyze_uploaded_video


def test_uploaded_video_exposes_canonical_frames_engine_and_3d_artifacts(tmp_path: Path) -> None:
    points = np.zeros((77, 3), dtype=np.float32)
    points[12] = [50.0, 25.0, 0.9]
    frame = soma77_to_canonical(
        points,
        width=100,
        height=50,
        provider="CoreMLExecutionProvider",
    )

    class FakeBackend:
        def process_video(self, video_path, output_dir):
            assert video_path == tmp_path / "clip.mp4"
            return GemXVideoAnalysis(
                frames=(frame,),
                motion=GemX3DMotion(
                    frame_count=1,
                    output_dir=str(output_dir),
                    pose_path=str(output_dir / "hpe_results.pt"),
                ),
            )

        def health(self):
            raise AssertionError("loaded frame provider should be authoritative")

    result = analyze_uploaded_video(
        tmp_path / "clip.mp4",
        tmp_path / "analysis",
        backend=FakeBackend(),
    )

    assert result.keypoint_frames == ({"left_shoulder": (50.0, 25.0)},)
    assert result.engine["name"] == "nvidia-gem-x"
    assert result.engine["provider"] == "CoreMLExecutionProvider"
    assert result.motion_3d["pose_path"].endswith("hpe_results.pt")
