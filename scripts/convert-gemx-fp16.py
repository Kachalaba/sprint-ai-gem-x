#!/usr/bin/env python3
"""Create the FP16 VitPose variant promised by GEM-X's macOS docs."""

from __future__ import annotations

import argparse
import warnings
from pathlib import Path

import onnx
from onnxconverter_common import float16


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gemx_root", type=Path)
    args = parser.parse_args()
    model_dir = args.gemx_root / "inputs" / "onnx"
    source = model_dir / "vitpose.onnx"
    target = model_dir / "vitpose_fp16.onnx"
    data_target = model_dir / "vitpose_fp16.onnx.data"
    if target.exists() and data_target.exists():
        print(f"FP16 VitPose already exists: {target}")
        return 0
    if not source.exists():
        raise SystemExit(f"Missing source model: {source}")

    print("Converting GEM-X VitPose to FP16 (one-time)...", flush=True)
    model = onnx.load(str(source), load_external_data=True)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        converted = float16.convert_float_to_float16(
            model,
            keep_io_types=True,
            disable_shape_infer=True,
        )
    onnx.save_model(
        converted,
        str(target),
        save_as_external_data=True,
        all_tensors_to_one_file=True,
        location=data_target.name,
        size_threshold=1024,
    )
    print(f"Created {target} ({data_target.stat().st_size / 1_000_000_000:.2f} GB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
