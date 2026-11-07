from pathlib import Path

import numpy as np
import soundfile

SAMPLE_RATE = 16_000


class PauseAudioStore:
    """16 kHz FLAC clips of pause audio, one per pause, in a directory of their own.

    Each clip is named after its pause id; pause ids sort by creation time, and after every save
    the store keeps the newest `cap` clips and deletes the older ones.
    """

    def __init__(self, directory: Path, cap: int):
        self._directory = directory
        self._cap = cap

    def save(self, pause_id: str, audio: np.ndarray) -> str:
        """Writes `audio` as the clip of `pause_id` and returns its path."""
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"{pause_id}.flac"
        soundfile.write(path, audio, SAMPLE_RATE, format="FLAC", subtype="PCM_16")
        clips = sorted(self._directory.glob("*.flac"))
        for old in clips[: max(len(clips) - self._cap, 0)]:
            old.unlink()
        return str(path)
