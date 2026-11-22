import numpy as np
import pytest
from scipy import signal
from tools.echo_check.echo_canceller import EchoCanceller
from tools.echo_check.echo_metrics import EchoMetrics

RATE = 16000


@pytest.mark.parametrize(
    ("backend", "module"), [("pywebrtc", "pywebrtc_audio"), ("livekit", "livekit")]
)
def test_the_residual_of_a_delayed_echo_is_at_least_10_db_lower(backend: str, module: str):
    pytest.importorskip(module)
    rng = np.random.default_rng(0)
    seconds = 6
    sos = signal.butter(4, [300, 3400], btype="band", fs=RATE, output="sos")
    far = signal.sosfilt(sos, rng.standard_normal(RATE * seconds)).astype(np.float32)
    far *= 0.2 / np.std(far)
    delay = RATE * 40 // 1000
    near = np.zeros_like(far)
    near[delay:] = far[:-delay] * 10 ** (-10 / 20)
    cleaned = EchoCanceller(backend).cancel(near, far, 0)
    tail = slice(-RATE * 2, None)
    metrics = EchoMetrics(50.0)
    assert metrics.level_dbfs(near[tail]) - metrics.level_dbfs(cleaned[tail]) >= 10.0
