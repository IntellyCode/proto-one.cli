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


async def until(condition, timeout: float = 2.0) -> None:
    """Waits for `condition` to hold, checking every millisecond, and asserts before `timeout`."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.001)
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


class BlockingCamera(FakeCamera):
    """Blocks every `read()` until `released` is set, then returns None."""

    reading = threading.Event()
    released = threading.Event()

    def read(self):
        """Blocks until `released` is set."""
        BlockingCamera.reading.set()
        BlockingCamera.released.wait(5.0)


async def test_stop_returns_and_warns_when_the_camera_blocks(tmp_path, monkeypatch):
    BlockingCamera.reading.clear()
    BlockingCamera.released.clear()
    monkeypatch.setattr(vision_service, "Camera", BlockingCamera)
    monkeypatch.setattr(vision_service, "JOIN_TIMEOUT_S", 0.1)
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    await service.start()
    await asyncio.to_thread(BlockingCamera.reading.wait, 5.0)
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    await asyncio.wait_for(service.stop(), 2.0)
    logger.remove(sink)
    assert CLOSED == []
    thread = service._thread
    alive = thread.is_alive()
    BlockingCamera.released.set()
    await asyncio.to_thread(thread.join, 5.0)
    assert alive and thread.daemon
    assert len(warnings) == 1 and "Vision thread still running" in warnings[0]
    assert CLOSED == ["camera", "face", "pose", "affect"]


def vision_threads() -> list[threading.Thread]:
    return [thread for thread in threading.enumerate() if thread.name == "vision"]


async def test_stop_twice_releases_the_camera_and_models_once(tmp_path):
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    await service.start()
    await service.stop()
    await service.stop()
    assert CLOSED == ["camera", "face", "pose", "affect"]
    assert vision_threads() == []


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


class SlowCamera(FakeCamera):
    """Camera whose `open()` blocks until `released` is set."""

    opening = threading.Event()
    released = threading.Event()

    def open(self):
        """Blocks until `released` is set."""
        SlowCamera.opening.set()
        SlowCamera.released.wait(5.0)


async def test_stop_during_camera_open_waits_for_the_load_and_releases_the_camera(
    tmp_path, monkeypatch
):
    SlowCamera.opening.clear()
    SlowCamera.released.clear()
    monkeypatch.setattr(vision_service, "Camera", SlowCamera)
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    start = asyncio.create_task(service.start())
    await asyncio.to_thread(SlowCamera.opening.wait, 5.0)
    start.cancel()
    stop = asyncio.create_task(service.stop())
    await until(lambda: start.cancelled())
    assert not stop.done()
    SlowCamera.released.set()
    await asyncio.wait_for(stop, 5.0)
    assert CLOSED == ["camera", "face", "pose", "affect"]
    assert vision_threads() == []


class FailingSlowCamera(FakeCamera):
    """Camera whose `open()` blocks until `released` is set, then raises."""

    opening = threading.Event()
    released = threading.Event()

    def open(self):
        """Blocks until `released` is set, then raises `RuntimeError`."""
        FailingSlowCamera.opening.set()
        FailingSlowCamera.released.wait(5.0)
        raise RuntimeError("Camera 0 did not open")


async def test_a_cancelled_start_logs_the_load_error_at_stop(tmp_path, monkeypatch):
    FailingSlowCamera.opening.clear()
    FailingSlowCamera.released.clear()
    monkeypatch.setattr(vision_service, "Camera", FailingSlowCamera)
    service = VisionService(config(), tmp_path, EventBus(asyncio.get_running_loop()))
    start = asyncio.create_task(service.start())
    await asyncio.to_thread(FailingSlowCamera.opening.wait, 5.0)
    start.cancel()
    infos = []
    sink = logger.add(infos.append, level="INFO")
    try:
        stop = asyncio.create_task(service.stop())
        await until(lambda: start.cancelled())
        FailingSlowCamera.released.set()
        await asyncio.wait_for(stop, 5.0)
    finally:
        logger.remove(sink)
    assert any("Vision load ended with Camera 0 did not open" in message for message in infos)


async def test_disabled_service_starts_nothing(tmp_path):
    service = VisionService(config(enabled=False), tmp_path, EventBus(asyncio.get_running_loop()))
    await service.start()
    await service.stop()
    assert service.latest_state() is None
    assert FakeFaceAnalyzer.calls == []
