from pathlib import Path

import numpy as np
import soundfile

from jarvis.turns.pause_audio_store import PauseAudioStore


def test_save_writes_a_16_khz_flac_named_after_the_pause(tmp_path: Path):
    audio = (0.2 * np.sin(np.linspace(0, 400 * np.pi, 16_000))).astype(np.float32)
    path = PauseAudioStore(tmp_path / "pause_audio", 3).save("P-01", audio)
    assert path == str(tmp_path / "pause_audio" / "P-01.flac")
    samples, rate = soundfile.read(path, dtype="float32")
    assert rate == 16_000
    assert np.allclose(samples, audio, atol=1e-4)


def test_store_keeps_the_newest_clips_and_deletes_the_oldest(tmp_path: Path):
    tmp_path.joinpath("notes.txt").write_text("kept")
    store = PauseAudioStore(tmp_path, 3)
    for i in range(5):
        store.save(f"P-0{i}", np.zeros(1600, np.float32))
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "P-02.flac",
        "P-03.flac",
        "P-04.flac",
        "notes.txt",
    ]
