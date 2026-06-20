import numpy as np
import pytest

from video_analysis.gemx_engine.keypoints import soma77_to_canonical


def test_soma_mapping_keeps_coordinates_confidence_and_whole_body() -> None:
    points = np.zeros((77, 3), dtype=np.float32)
    points[12] = [320.0, 120.0, 0.92]

    result = soma77_to_canonical(points, width=640, height=480, threshold=0.5)

    shoulder = result.canonical["left_shoulder"]
    assert shoulder.x == 320.0
    assert shoulder.normalized_x == 0.5
    assert shoulder.normalized_y == 0.25
    assert shoulder.confidence == pytest.approx(0.92)
    assert set(result.whole_body) == {12}


def test_soma_mapping_omits_low_confidence_points() -> None:
    points = np.zeros((77, 3), dtype=np.float32)
    points[12] = [320.0, 120.0, 0.49]

    result = soma77_to_canonical(points, width=640, height=480, threshold=0.5)

    assert "left_shoulder" not in result.canonical
    assert result.whole_body == {}


def test_soma_mapping_rejects_invalid_input_shape() -> None:
    with pytest.raises(ValueError, match=r"\(77, 3\)"):
        soma77_to_canonical(np.zeros((33, 3)), width=640, height=480)


def test_soma_mapping_exposes_running_toe_aliases() -> None:
    points = np.zeros((77, 3), dtype=np.float32)
    points[71] = [100.0, 200.0, 0.9]
    points[76] = [300.0, 200.0, 0.9]

    result = soma77_to_canonical(points, width=640, height=480)

    assert result.canonical["left_toe"] is result.canonical["left_foot_index"]
    assert result.canonical["right_toe"] is result.canonical["right_foot_index"]
