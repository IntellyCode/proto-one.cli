import numpy as np
import soundfile
from tools.clip_script import SAMPLE_RATE, ClipScript


def write(path, seconds: float, rate: int = SAMPLE_RATE):
    soundfile.write(path, np.full(round(seconds * rate), 0.25, np.float32), rate)
    return str(path)


def test_items_join_with_lead_gaps_and_explicit_silences(tmp_path):
    first = write(tmp_path / "a.wav", 1.0)
    second = write(tmp_path / "b.wav", 0.5)
    third = write(tmp_path / "c.wav", 0.25)
    script = ClipScript([first, second, "2", third], lead_s=0.5, gap_s=0.1)
    rows = script.describe()
    assert [name for name, _, _ in rows] == [
        "silence",
        "a.wav",
        "silence",
        "b.wav",
        "silence",
        "c.wav",
    ]
    assert [round(end - start, 2) for _, start, end in rows] == [0.5, 1.0, 0.1, 0.5, 2.0, 0.25]
    assert len(script.waveform()) == round(4.35 * SAMPLE_RATE)


def test_other_sample_rates_resample_to_16_khz(tmp_path):
    clip = write(tmp_path / "wide.wav", 1.0, rate=48_000)
    waveform = ClipScript([clip], lead_s=0.0, gap_s=0.0).waveform()
    assert len(waveform) == SAMPLE_RATE
    assert waveform.dtype == np.float32
