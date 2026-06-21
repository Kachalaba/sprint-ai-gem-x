#!/usr/bin/env python3
"""Run NVIDIA GEM-X temporal 3D on Apple MPS without CUDA-only rendering."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

import torch  # noqa: E402
from lightning_fabric.utilities.device_dtype_mixin import _DeviceDtypeModuleMixin  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from video_analysis.gemx_engine.vendor import _load_demo_module  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gemx-root", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()

    gemx_root = args.gemx_root.resolve()
    video_path = args.video.resolve()
    output_root = args.output_root.resolve()
    os.chdir(gemx_root)
    sys.path.insert(0, str(gemx_root))
    demo = _load_demo_module(gemx_root)

    # GEM-X's ONNX stages still use CoreML. The small EnDecoder/SOMA stage must
    # stay on CPU because NVIDIA Warp has no MPS backend.
    device = torch.device("cpu")
    original_tensor_cuda = torch.Tensor.cuda
    original_module_cuda = torch.nn.Module.cuda
    original_tensor_to = torch.Tensor.to
    original_module_to = torch.nn.Module.to
    original_lightning_cuda = _DeviceDtypeModuleMixin.cuda

    def remap_cuda(args, kwargs):
        args = list(args)
        if args and str(args[0]).startswith("cuda"):
            args[0] = device
        if "device" in kwargs and str(kwargs["device"]).startswith("cuda"):
            kwargs = {**kwargs, "device": device}
        return tuple(args), kwargs

    def tensor_to(self, *args, **kwargs):
        args, kwargs = remap_cuda(args, kwargs)
        return original_tensor_to(self, *args, **kwargs)

    def module_to(self, *args, **kwargs):
        args, kwargs = remap_cuda(args, kwargs)
        return original_module_to(self, *args, **kwargs)

    torch.Tensor.cuda = lambda self, *a, **kw: self.to(device)  # type: ignore[method-assign]
    torch.nn.Module.cuda = lambda self, *a, **kw: self.to(device)  # type: ignore[method-assign]
    _DeviceDtypeModuleMixin.cuda = lambda self, *a, **kw: self.to(device)  # type: ignore[method-assign]
    torch.Tensor.to = tensor_to  # type: ignore[method-assign]
    torch.nn.Module.to = module_to  # type: ignore[method-assign]
    try:
        cfg = demo._build_cfg(
            SimpleNamespace(
                video=str(video_path),
                output_root=str(output_root),
                static_cam=True,
                verbose=False,
                ckpt=None,
                exp="gem_soma_regression",
            )
        )
        demo.run_preprocess_fast(cfg, force_pytorch=False, no_imgfeat=True)
        data = demo.load_data_dict(cfg, no_imgfeat=True)

        from gem.utils.soma_utils.soma_layer import SomaLayer as NvidiaSomaLayer

        class CPUSomaLayer(NvidiaSomaLayer):
            def __init__(self, *args, **kwargs):
                kwargs["device"] = "cpu"
                super().__init__(*args, **kwargs)

        import gem.gem as gem_module
        import gem.network.endecoder as endecoder_module
        import gem.pipeline.gem_pipeline as pipeline_module

        gem_module.SomaLayer = CPUSomaLayer
        endecoder_module.SomaLayer = CPUSomaLayer
        pipeline_module.SomaLayer = CPUSomaLayer
        prediction = demo.run_inference_fast(
            cfg,
            data,
            force_pytorch=False,
            no_imgfeat=True,
            use_ddim=False,
        )
        torch.save(prediction, cfg.paths.hpe_results)
        print(f"Saved GEM-X temporal 3D: {cfg.paths.hpe_results}")
    finally:
        torch.Tensor.cuda = original_tensor_cuda  # type: ignore[method-assign]
        torch.nn.Module.cuda = original_module_cuda  # type: ignore[method-assign]
        _DeviceDtypeModuleMixin.cuda = original_lightning_cuda  # type: ignore[method-assign]
        torch.Tensor.to = original_tensor_to  # type: ignore[method-assign]
        torch.nn.Module.to = original_module_to  # type: ignore[method-assign]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
