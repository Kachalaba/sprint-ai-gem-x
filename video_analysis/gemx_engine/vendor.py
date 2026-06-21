"""Narrow adapter around the pinned official NVIDIA GEM-X source tree."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Callable, Optional, Protocol

import numpy as np

from .tracking import GemXOpticalFlowTracker


@dataclass(frozen=True)
class VendorVideoResult:
    """Raw official GEM-X artifacts produced for one uploaded video."""

    keypoints: np.ndarray
    width: int
    height: int
    output_dir: Path
    pose_path: Optional[Path] = None
    in_camera_video: Optional[Path] = None
    global_video: Optional[Path] = None


class _Detector(Protocol):
    def detect(self, frame: np.ndarray): ...


class _CoreMLSafeDetector:
    """Keep CoreML fast, but survive its zero-detection dynamic-shape bug."""

    def __init__(self, primary: _Detector, cpu_factory: Callable[[], _Detector]) -> None:
        self._primary = primary
        self._cpu_factory = cpu_factory
        self._cpu: Optional[_Detector] = None

    def detect(self, frame: np.ndarray):
        detector = self._cpu or self._primary
        try:
            return detector.detect(frame)
        except Exception as exc:
            message = str(exc)
            if self._cpu is not None or not (
                "CoreML" in message and ("dynamic shape" in message or "zero elements" in message)
            ):
                raise
            self._cpu = self._cpu_factory()
            return self._cpu.detect(frame)


def _existing_path(path: Path) -> Optional[Path]:
    """Return an optional artifact only when the vendor actually created it."""

    return path if path.exists() else None


def _create_cpu_yolox_detector() -> _Detector:
    """Build the pinned official detector with CPU-only ORT providers."""

    import onnxruntime as ort
    from gem.utils.yolox_detector import YOLOXDetector, _download_yolox_onnx

    detector = YOLOXDetector.__new__(YOLOXDetector)
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    detector.sess = ort.InferenceSession(
        _download_yolox_onnx(),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    detector.input_size = (640, 640)
    detector.score_thr = 0.5
    detector.nms_thr = 0.45
    return detector


def _load_demo_module(gemx_root: Path) -> ModuleType:
    module_path = gemx_root / "scripts" / "demo" / "demo_soma_onnx.py"
    spec = importlib.util.spec_from_file_location("sprint_gemx_onnx_demo", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load the official GEM-X ONNX demo at {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OfficialGemXRuntime:
    """Lazily loaded official YOLOX + VitPose ONNX/CoreML runtime."""

    def __init__(self, gemx_root: Optional[Path] = None) -> None:
        self.project_root = Path(__file__).resolve().parents[2]
        self.gemx_root = (gemx_root or self.project_root / "vendor" / "GEM-X").resolve()
        if not (self.gemx_root / "gem").is_dir():
            raise RuntimeError("GEM-X submodule is missing; run git submodule update --init --recursive")

        root_text = str(self.gemx_root)
        if root_text not in sys.path:
            sys.path.insert(0, root_text)

        self._demo = _load_demo_module(self.gemx_root)
        vitpose_path = self.gemx_root / "inputs" / "onnx" / "vitpose.onnx"
        trt_path = self.gemx_root / "outputs" / "trt" / "vitpose.engine"
        self._vitpose, self._vitpose_backend = self._demo.load_vitpose(
            onnx_path=str(vitpose_path), trt_path=str(trt_path)
        )
        if self._vitpose_backend == "pytorch":
            raise RuntimeError("GEM-X VitPose ONNX assets are unavailable; run scripts/setup-gemx-macos.sh")

        from gem.utils.yolox_detector import YOLOXDetector

        self._detector = _CoreMLSafeDetector(
            YOLOXDetector(device="cpu"),
            _create_cpu_yolox_detector,
        )
        self._tracker = GemXOpticalFlowTracker(self._infer_full_frame)
        self.provider = self._active_provider()
        self.models_ready = True
        self.model_version = self._read_version()

    def _active_provider(self) -> str:
        if self._vitpose_backend == "coreml":
            return "CoreMLExecutionProvider"
        session = getattr(self._vitpose, "sess", None)
        if session is not None:
            providers = session.get_providers()
            if providers:
                return str(providers[0])
        return str(self._vitpose_backend)

    def _read_version(self) -> str:
        try:
            return subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=self.gemx_root,
                text=True,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    def infer_frame(self, frame: np.ndarray, track_id: Optional[int] = None) -> tuple[np.ndarray, int]:
        """Run the official detector and 77-point VitPose model on one BGR frame."""

        return self._tracker.update(frame, track_id)

    def _infer_full_frame(self, frame: np.ndarray, track_id: Optional[int] = None) -> tuple[np.ndarray, int]:
        """Run one precise GEM-X correction without blocking later flow frames."""

        import torch

        boxes, _scores = self._detector.detect(frame)
        if len(boxes) == 0:
            return np.zeros((77, 3), dtype=np.float32), -1

        areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        box = torch.from_numpy(boxes[int(np.argmax(areas))][None]).float()
        bbx_xys = self._demo.get_bbx_xys_from_xyxy(box, base_enlarge=1.2).float()
        keypoints = self._demo.run_vitpose_onnx(
            self._vitpose,
            self._vitpose_backend,
            np.asarray([frame]),
            bbx_xys,
            batch_size=1,
        )
        if hasattr(keypoints, "detach"):
            keypoints = keypoints.detach().cpu().numpy()
        return np.asarray(keypoints[0], dtype=np.float32), 0 if track_id is None else track_id

    def infer_video(self, video_path: Path, output_dir: Path) -> VendorVideoResult:
        """Run NVIDIA's full accelerated temporal pipeline and load its artifacts."""

        import cv2
        import torch

        video_path = Path(video_path).resolve()
        output_dir = Path(output_dir).resolve()
        if not video_path.exists():
            raise FileNotFoundError(video_path)
        output_dir.mkdir(parents=True, exist_ok=True)

        python = self.gemx_root / ".venv" / "bin" / "python"
        if not python.exists():
            python = Path(sys.executable)
        command = [
            str(python),
            str(self.project_root / "scripts" / "run-gemx-macos-3d.py"),
            "--gemx-root",
            str(self.gemx_root),
            "--video",
            str(video_path),
            "--output-root",
            str(output_dir),
        ]
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(self.gemx_root), env.get("PYTHONPATH", "")]))
        subprocess.run(command, cwd=self.gemx_root, env=env, check=True)

        result_dir = output_dir / video_path.stem
        keypoint_path = result_dir / "preprocess" / "vitpose.pt"
        if not keypoint_path.exists():
            raise RuntimeError(f"GEM-X did not produce {keypoint_path}")
        keypoints = torch.load(keypoint_path, map_location="cpu", weights_only=False)
        if isinstance(keypoints, tuple):
            keypoints = keypoints[0]
        if hasattr(keypoints, "detach"):
            keypoints = keypoints.detach().cpu().numpy()

        capture = cv2.VideoCapture(str(video_path))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        capture.release()
        return VendorVideoResult(
            keypoints=np.asarray(keypoints, dtype=np.float32),
            width=width,
            height=height,
            output_dir=result_dir,
            pose_path=_existing_path(result_dir / "hpe_results.pt"),
            in_camera_video=_existing_path(result_dir / f"{video_path.stem}_1_incam.mp4"),
            global_video=_existing_path(result_dir / f"{video_path.stem}_2_global.mp4"),
        )

    def close(self) -> None:
        self._tracker.close()
        self._detector = None
        self._vitpose = None
