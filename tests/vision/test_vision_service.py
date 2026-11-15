import asyncio
import threading
import time

import numpy as np
import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.vision_config import VisionConfig
from jarvis.contracts.events.human_state import HumanState
from jarvis.contracts.ports.face_source_port import FaceSourcePort
from jarvis.contracts.records.expression import Expression
from jarvis.vision import VisionService, vision_service
from jarvis.vision.face_observation import FaceObservation
from jarvis.vision.pose_observation import PoseObservation

N_FRAMES = 91


BLENDSHAPES = {
    name: 0.2
    for name in (
        "jawOpen",
        "browDownLeft",
        "browDownRight",
        "eyeBlinkLeft",
        "eyeBlinkRight",
        "mouthSmileLeft",
        "mouthSmileRight",
        "mouthUpperUpLeft",
        "mouthUpperUpRight",
        "mouthFunnel",
        "mouthPucker",
    )
}
SEATED = [(0.5, 0.5, 0.0)] * 33
for index, point in {0: (0.5, 0.35), 11: (0.38, 0.55), 12: (0.62, 0.55)}.items():
    SEATED[index] = (*point, 0.99)
HAPPY = Expression(top_label="happiness", valence=0.6, arousal=0.4, conf=0.7)
CLOSED: list[str] = []


class FakeCamera:
    """Delivers `N_FRAMES` black frames at 30 fps ending now, then sets `exhausted`."""

    exhausted = threading.Event()

    def __init__(self, index: int):
        self._t0 = time.time() - N_FRAMES / 30
        self._i = 0

    def open(self):
        """Opens nothing."""

    def read(self):
        """Returns the next frame, or None once all are delivered."""
        if self._i == N_FRAMES:
            FakeCamera.exhausted.set()
            return None
        self._i += 1
        working = np.zeros((480, 640, 3), dtype=np.uint8)
        full = np.zeros((720, 1280, 3), dtype=np.uint8)
        return working, full, self._t0 + (self._i - 1) / 30

    def close(self):
        """Records the close in `CLOSED`."""
        CLOSED.append("camera")


class FakeFaceAnalyzer:
    """Records call times and reports one face looking at the screen."""

    calls: list[float] = []

    def __init__(self, model_path):
        pass

    def analyze(self, rgb, ts):
        """Returns a fixed face observation."""
        FakeFaceAnalyzer.calls.append(ts)
        return FaceObservation(
            ts=ts,
            n_faces=1,
            blendshapes=BLENDSHAPES,
            head_yaw_deg=15.0,
            head_pitch_deg=5.0,
            iris_offset=(0.0, 0.0),
            face_box=(200, 100, 400, 300),
        )

    def close(self):
        """Records the close in `CLOSED`."""
        CLOSED.append("face")


class FakePoseAnalyzer:
    """Records call times and reports one seated person."""

    calls: list[float] = []

    def __init__(self, model_path):
        pass

    def analyze(self, rgb, ts):
        """Returns a fixed pose observation."""
        FakePoseAnalyzer.calls.append(ts)
        return PoseObservation(ts=ts, n_people=1, keypoints=SEATED)

    def close(self):
        """Records the close in `CLOSED`."""
        CLOSED.append("pose")


class FakeAffectAnalyzer:
    """Records face boxes and reports a happy expression."""

    calls: list[tuple[int, int, int, int] | None] = []

    def __init__(self, model_path, enabled):
        pass

    def analyze(self, rgb, face_box):
        """Returns `HAPPY`."""
        FakeAffectAnalyzer.calls.append(face_box)
        return HAPPY

    def close(self):
        """Records the close in `CLOSED`."""
        CLOSED.append("affect")


def config(**fields) -> VisionConfig:
    base = dict(
        enabled=True,
        camera_index=0,
        face_hz=15,
        pose_hz=3,
        affect_hz=2,
        screen_cone_deg=(25.0, 15.0),
        agent_cone_deg=10.0,
        debounce_s=2.0,
    )
    return VisionConfig(**(base | fields))


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeCamera.exhausted.clear()
    CLOSED.clear()
    for fake in (FakeFaceAnalyzer, FakePoseAnalyzer, FakeAffectAnalyzer):
        fake.calls.clear()
    monkeypatch.setattr(vision_service, "Camera", FakeCamera)
    monkeypatch.setattr(vision_service, "FaceAnalyzer", FakeFaceAnalyzer)
    monkeypatch.setattr(vision_service, "PoseAnalyzer", FakePoseAnalyzer)
    monkeypatch.setattr(vision_service, "AffectAnalyzer", FakeAffectAnalyzer)


async def test_runs_analyzers_at_configured_rates_and_publishes_states(tmp_path):
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(HumanState)
    service = VisionService(config(), tmp_path, bus)
    port: FaceSourcePort = service
    await service.start()
    await asyncio.to_thread(FakeCamera.exhausted.wait, 5.0)
    events = subscription.__aiter__()
    states = [await asyncio.wait_for(anext(events), 1.0) for _ in range(4)]
    await service.stop()

    assert len(FakeFaceAnalyzer.calls) == 46
    assert len(FakePoseAnalyzer.calls) == 10
    assert len(FakeAffectAnalyzer.calls) == 7
    assert [s.ts - states[0].ts for s in states] == pytest.approx([0.0, 1.0, 2.0, 3.0])
    assert all(s.identity is None for s in states)
    latest = port.latest_state()
    assert latest == states[-1]
    assert latest.attention == "screen" and latest.expression == HAPPY
    assert latest.present and latest.n_people == 1
    frames = port.window(10_000)
    assert len(frames) == 8 and frames[-1].face_present and frames[-1].jaw_open == 0.2
    grabbed = service.recent_frames()
    gaps = np.diff([f.ts for f in grabbed])
    assert len(grabbed) == 4 and (gaps >= 0.5).all() and (gaps < 0.6).all()
    assert grabbed[-1].ts == pytest.approx(states[-1].ts)
    assert grabbed[-1].rgb.shape == (432, 768, 3)


class RaisingCamera(FakeCamera):
    """Camera whose `read()` raises."""

    def read(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("read failed")


async def test_a_raising_camera_ends_the_thread_with_a_log_and_releases(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(vision_service, "Camera", RaisingCamera)
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    errors = []
    sink = logger.add(errors.append, level="ERROR")
    try:
        await service.start()
        thread = service._thread
        await asyncio.to_thread(thread.join, 5.0)
    finally:
        logger.remove(sink)
    assert not thread.is_alive()
    assert any("Vision thread failed" in message for message in errors)
    assert CLOSED == ["camera", "face", "pose", "affect"]
    await service.stop()


def vision_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "vision"]


class FailingCamera(FakeCamera):
    """Camera whose `open()` raises, as a camera without permission."""

    def open(self):
        """Raises `RuntimeError`."""
        raise RuntimeError("Camera 0 did not open")


async def test_camera_open_failure_releases_the_models(tmp_path, monkeypatch):
    monkeypatch.setattr(vision_service, "Camera", FailingCamera)
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    with pytest.raises(RuntimeError, match="did not open"):
        await service.start()
    await service.stop()
    await service.stop()
    assert CLOSED == ["face", "pose", "affect"]
    assert vision_threads() == []


async def test_disabled_service_starts_nothing(tmp_path):
    service = VisionService(config(enabled=False), tmp_path, EventBus(asyncio.get_running_loop()))
    await service.start()
    await service.stop()
    assert service.latest_state() is None
    assert FakeFaceAnalyzer.calls == []
