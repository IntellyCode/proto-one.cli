import time

import numpy as np
from scipy.signal import lfilter

from jarvis.audio.echo_health import EchoHealth

RATE = 16000
LAG = 2236


def _blocks(near, far, cleaned):
    size = 512
    return [
        (near[i : i + size], far[i : i + size], cleaned[i : i + size])
        for i in range(0, len(near) - size + 1, size)
    ]


def _signals(seconds=6, other=0.01, attenuation=0.1):
    rng = np.random.default_rng(0)
    n = seconds * RATE
    far = lfilter([1.0, 0.8], [1.0, -0.6], rng.standard_normal(n)) * 0.1
    room = np.zeros(200)
    room[[0, 20, 60, 150]] = [0.5, 0.3, -0.2, 0.1]
    echo = np.concatenate([np.zeros(LAG), lfilter(room, [1.0], far)])[:n]
    near = echo + other * rng.standard_normal(n)
    cleaned = attenuation * echo + other * rng.standard_normal(n)
    return near.astype(np.float32), far.astype(np.float32), cleaned.astype(np.float32)


def test_the_health_line_reports_the_removed_echo_and_the_lag():
    near, far, cleaned = _signals(attenuation=0.1)
    line = EchoHealth().line(_blocks(near, far, cleaned))
    removed = float(line.split("removed_db=")[1].split(" ")[0])
    lag = float(line.split("lag_ms=")[1].split(" ")[0])
    assert abs(removed - 20.0) < 2.0
    assert abs(lag - LAG / 16) < 1.0


def test_a_quiet_reference_reads_unknown():
    near, far, cleaned = _signals()
    line = EchoHealth().line(_blocks(near, far * 1e-5, cleaned))
    assert "unknown" in line


def test_an_echo_below_the_other_sound_reads_unknown():
    near, far, cleaned = _signals(other=1.0)
    assert "unknown" in EchoHealth().line(_blocks(near, far, cleaned))


def test_the_background_thread_logs_the_line():
    from loguru import logger

    lines = []
    sink = logger.add(lines.append, level="DEBUG")
    near, far, cleaned = _signals(seconds=3)
    EchoHealth().report(_blocks(near, far, cleaned))
    deadline = time.time() + 5
    while not lines and time.time() < deadline:
        time.sleep(0.01)
    logger.remove(sink)
    assert "Echo health: seconds=3.0" in str(lines[0])


def test_ten_seconds_cost_well_under_100_ms():
    near, far, cleaned = _signals(seconds=10)
    blocks = _blocks(near, far, cleaned)
    health = EchoHealth()
    start = time.process_time()
    health.line(blocks)
    assert time.process_time() - start < 0.1
