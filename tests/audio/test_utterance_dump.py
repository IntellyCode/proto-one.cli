import json
import time

import numpy as np
import soundfile

from jarvis.audio.utterance_dump import UtteranceDump

START_TS = time.mktime((2026, 1, 2, 3, 4, 5, 0, 0, -1))


def meta(utterance_id: str, start_ts: float = START_TS) -> dict:
    return {
        "utterance_id": utterance_id,
        "start_ts": start_ts,
        "closed_ts": start_ts + 1.0,
        "closed_by": "flush",
        "edges": [{"edge": "start", "ts": start_ts + 0.2}],
        "partials": [
            {"published_ts": start_ts + 0.5, "audio_end_ts": start_ts + 0.4, "text": "hi"}
        ],
        "final_text": "hi",
    }


def test_the_dump_thread_writes_the_utterance_folder(tmp_path):
    dump = UtteranceDump(tmp_path, 10)
    dump.write(np.full(1600, 0.25, np.float32), meta("U_a"))
    deadline = time.monotonic() + 5
    while not list(tmp_path.glob("*/meta.json")) and time.monotonic() < deadline:
        time.sleep(0.01)
    [folder] = tmp_path.iterdir()
    assert folder.name == "20260102-030405-U_a"
    assert json.loads((folder / "meta.json").read_text()) == meta("U_a")


def test_audio_is_mono_float_at_16_khz(tmp_path):
    dump = UtteranceDump(tmp_path, 10)
    dump._save(np.full(1600, 0.25, np.float32), meta("U_b"))
    path = tmp_path / "20260102-030405-U_b" / "audio.wav"
    info = soundfile.info(path)
    assert (info.samplerate, info.channels, info.subtype) == (16_000, 1, "FLOAT")
    samples, _ = soundfile.read(path, dtype="float32")
    np.testing.assert_allclose(samples, np.full(1600, 0.25, np.float32))


def test_the_dump_keeps_the_newest_folders(tmp_path):
    for name in ("20260101-000001-a", "20260101-000002-b", "20260101-000003-c"):
        (tmp_path / name).mkdir()
    dump = UtteranceDump(tmp_path, 2)
    dump._save(np.zeros(160, np.float32), meta("d", time.mktime((2026, 1, 1, 0, 0, 4, 0, 0, -1))))
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "20260101-000003-c",
        "20260101-000004-d",
    ]
