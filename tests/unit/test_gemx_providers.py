import pytest

from video_analysis.gemx_engine.providers import choose_providers


def test_provider_order_prefers_coreml() -> None:
    assert choose_providers(["CPUExecutionProvider", "CoreMLExecutionProvider"]) == [
        "CoreMLExecutionProvider",
        "CPUExecutionProvider",
    ]


def test_provider_selection_falls_back_explicitly_to_cpu() -> None:
    assert choose_providers(["CPUExecutionProvider"]) == ["CPUExecutionProvider"]


def test_provider_selection_rejects_unsupported_runtime() -> None:
    with pytest.raises(RuntimeError, match="No supported ONNX Runtime provider"):
        choose_providers(["CUDAExecutionProvider"])
