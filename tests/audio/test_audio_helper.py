import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from jarvis.audio.duplex_child import ANOMALY_RECORD, FRAME_RECORD
from jarvis.helpers.helper_error import HelperError
from jarvis.helpers.helper_process import HelperProcess
from jarvis.helpers.sample_ring import SampleRing

IMPORT = (
    "import resource, sys, jarvis.audio.audio_helper\n"
    "print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)\n"
    "print(' '.join(sys.modules))\n"
)
HEAVY = ("mlx", "onnxruntime", "torch", "pydantic", "loguru", "jarvis.audio.speech_input")
REFUSING = """
import sys

import sounddevice as sd


class Refused:
    def __init__(self, **kwargs):
        if sys.argv[1] == "absent":
            raise ValueError("No input device matching 'AirPods'")
        raise sd.PortAudioError("Invalid sample rate")


class Opened:
    def __init__(self, **kwargs):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass


sd.Stream = Refused
sd.OutputStream = sd.InputStream = Refused if sys.argv[1] in ("refuse", "absent") else Opened
from jarvis.audio.audio_helper import main

main()
"""


def test_the_audio_helper_imports_only_its_own_work():
    result = subprocess.run(
        [sys.executable, "-c", IMPORT], capture_output=True, text=True, check=True
    )
    rss, modules = result.stdout.splitlines()
    names = modules.split()
    assert float(rss) < 70
    assert [name for name in names if name.split(".")[0] in HEAVY or name.startswith(HEAVY)] == []


@pytest.fixture
def spec():
    rings = [
        SampleRing.create(24_000, np.float32),
        SampleRing.create(64, FRAME_RECORD),
        SampleRing.create(64, ANOMALY_RECORD),
        SampleRing.create(24_000, np.uint8),
    ]
    yield {
        **{
            key: {"name": ring.name, "capacity": capacity}
            for key, ring, capacity in zip(
                ("play", "frames", "anomalies", "cue"), rings, (24_000, 64, 64, 24_000), strict=True
            )
        },
        "input_device": None,
        "output_device": None,
        "blocksize": 480,
        "latency": None,
        "echo_cancel": True,
        "noise_suppression": False,
    }
    for ring in rings:
        ring.unlink()
        ring.close()


def run(act: str, spec: dict, log: Path, readies: list[dict]) -> HelperProcess:
    """Starts the audio helper with PortAudio's streams replaced as `act` says."""
    process = HelperProcess(
        "audio",
        [sys.executable, "-c", REFUSING, act],
        spec,
        log,
        True,
        readies.append,
        lambda payload: None,
        lambda: None,
        lambda code: None,
    )
    process.start()
    return process


def test_a_refused_duplex_stream_opens_separate_streams(spec: dict, tmp_path: Path):
    readies: list[dict] = []
    process = run("open", spec, tmp_path / "audio.log", readies)
    process.close()
    assert readies == [{"mode": "separate", "reason": "Invalid sample rate"}]


def test_refused_separate_streams_report_failed_with_both_errors(spec: dict, tmp_path: Path):
    with pytest.raises(HelperError, match="duplex stream: .*; separate streams: "):
        run("refuse", spec, tmp_path / "audio.log", [])


def test_an_absent_device_reports_failed_with_both_errors(spec: dict, tmp_path: Path):
    with pytest.raises(
        HelperError, match="duplex stream: No input device matching 'AirPods'; separate streams: "
    ):
        run("absent", spec, tmp_path / "audio.log", [])
