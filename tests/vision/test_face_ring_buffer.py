import time

from jarvis.contracts.records.face_frame import FaceFrame
from jarvis.vision.face_ring_buffer import FaceRingBuffer


def frame(ts: float) -> FaceFrame:
    return FaceFrame(
        ts=ts,
        face_present=True,
        gaze="screen",
        gaze_conf=0.8,
        head_yaw_deg=0.0,
        head_pitch_deg=10.0,
        jaw_open=0.0,
        brow_lowerer=0.0,
        eyes_closed=0.0,
        lip_corner_pull=0.0,
        upper_lip_raiser=0.0,
        mouth_funnel_or_pucker=0.0,
    )


def test_window_returns_frames_inside_the_window_oldest_first():
    buffer = FaceRingBuffer()
    now = time.time()
    for age_ms in (900, 600, 300, 100, 0):
        buffer.push(frame(now - age_ms / 1000))
    assert [round((now - f.ts) * 1000) for f in buffer.window(500)] == [300, 100, 0]


def test_holds_the_last_eight_frames():
    buffer = FaceRingBuffer()
    now = time.time()
    frames = [frame(now - (11 - i) / 15) for i in range(12)]
    for f in frames:
        buffer.push(f)
    assert buffer.window(10_000) == frames[4:]
