from pathlib import Path


def test_gemx_setup_targets_apple_coreml() -> None:
    script = Path("scripts/setup-gemx-macos.sh").read_text()

    assert "scripts/setup_mac.sh" in script
    assert "CoreMLExecutionProvider" in script
    assert "download_all_onnx" in script
    assert "download_checkpoint" in script
    assert "download_soma_data" in script
    assert 'uv pip install --python "$GEMX_PYTHON"' in script
    assert '"$GEMX_PYTHON" -m pip' not in script
    assert "convert-gemx-fp16.py" in script


def test_macos_3d_runner_redirects_lightning_cuda_to_cpu() -> None:
    script = Path("scripts/run-gemx-macos-3d.py").read_text()

    assert "_DeviceDtypeModuleMixin.cuda" in script
