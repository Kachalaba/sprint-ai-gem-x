from pathlib import Path


def test_gemx_setup_targets_apple_coreml() -> None:
    script = Path("scripts/setup-gemx-macos.sh").read_text()

    assert "scripts/setup_mac.sh" in script
    assert "CoreMLExecutionProvider" in script
    assert "download_all_onnx" in script
