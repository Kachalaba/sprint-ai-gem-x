import json

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.api import rehabilitation  # noqa: E402


def _jpeg() -> bytes:
    ok, encoded = cv2.imencode(".jpg", np.zeros((32, 48, 3), dtype=np.uint8))
    assert ok
    return encoded.tobytes()


class FakeSession:
    id = "session-123"

    def __init__(self) -> None:
        self.sequence = 0

    def process_frame(self, frame, calibrate=False):
        self.sequence += 1
        return {
            "session_id": self.id,
            "sequence": self.sequence,
            "pose_detected": True,
            "landmarks": {"left_shoulder": {"x": 0.3, "y": 0.3}},
            "posture": {"available": True},
            "camera_level": {
                "angle_deg": 0.0 if calibrate else 0.4,
                "status": "level",
            },
            "report": None,
            "performance": {"inference_fps": 24.0, "dropped_frames": 0},
            "motion_3d": {"frame_count": 120},
            "motion_3d_age_ms": 20.0,
        }


class FakeRegistry:
    def __init__(self) -> None:
        self.session = FakeSession()
        self.deleted = []

    def get(self, session_id):
        return self.session if session_id == self.session.id else None

    def delete(self, session_id):
        self.deleted.append(session_id)
        return True


def test_live_websocket_streams_binary_frames_and_control_messages(monkeypatch) -> None:
    registry = FakeRegistry()
    monkeypatch.setattr(rehabilitation, "live_registry", registry)
    app = FastAPI()
    app.include_router(rehabilitation.router, prefix="/api/analysis")

    with TestClient(app).websocket_connect(
        "/api/analysis/rehabilitation/live/session-123/stream"
    ) as socket:
        socket.send_bytes(_jpeg())
        first = socket.receive_json()
        socket.send_text(json.dumps({"type": "calibrate"}))
        socket.send_bytes(_jpeg())
        calibrated = socket.receive_json()
        socket.send_text(json.dumps({"type": "close"}))
        closed = socket.receive_json()

    assert first["sequence"] == 1
    assert first["performance"]["inference_fps"] == 24.0
    assert first["motion_3d"]["frame_count"] == 120
    assert calibrated["camera_level"]["angle_deg"] == 0.0
    assert closed == {"type": "closed"}
    assert registry.deleted == ["session-123"]
