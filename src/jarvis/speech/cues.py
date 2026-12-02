from collections.abc import Callable
from math import gcd
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile
import soxr
from loguru import logger
from scipy.signal import resample_poly

from jarvis.bus import EventBus
from jarvis.contracts import ListeningChanged, TranscriptionChanged
from jarvis.speech.audio_player import SAMPLE_RATE

DERIVED_SEMITONES = 3


class Cues:
    """The two short sounds that mark the owner's switches: an on cue and an off cue.

    The constructor decodes `on_path` once: it averages the channels to mono, resamples to the
    player's 24 kHz, scales by `gain_db` decibels and clips to [-1, 1]. With `off` set to `derived`,
    the off cue is the on cue a minor third lower, made by resampling it at every start; with a
    path, the off cue is that file, decoded the same way. `run()` follows `ListeningChanged` and
    `TranscriptionChanged` on `bus` and calls `play`: the on cue when the owner's name or his mute
    key opens the gate and when transcription starts; the off cue when his mute key closes the gate
    and when his key ends transcription. The gate's other closings, and
    transcription ending at an opening of the gate, play nothing, so one switch plays one cue.
    With `transcription_sound` false, the transcription events play nothing.
    `chime()` plays the on cue on System 1's call.
    """

    def __init__(
        self,
        on_path: Path,
        off: Path | Literal["derived"],
        gain_db: float,
        bus: EventBus,
        play: Callable[[np.ndarray], None],
        transcription_sound: bool,
    ):
        self._bus = bus
        self._transcription_sound = transcription_sound
        self._play = play
        self.on = _decode(on_path, gain_db)
        self.off = _lowered(self.on) if off == "derived" else _decode(off, gain_db)

    async def run(self):
        """Plays the cue of each switch the owner makes.

        A failed play logs a warning and the task goes on.
        """
        subscription = self._bus.subscribe(ListeningChanged, TranscriptionChanged)
        try:
            async for event in subscription:
                match event:
                    case ListeningChanged(muted=False, reason="name" | "owner"):
                        self._sound(self.on, "on")
                    case ListeningChanged(muted=True, reason="owner"):
                        self._sound(self.off, "off")
                    case TranscriptionChanged(on=True) if self._transcription_sound:
                        self._sound(self.on, "on")
                    case TranscriptionChanged(on=False, source="key") if self._transcription_sound:
                        self._sound(self.off, "off")
        finally:
            subscription.close()

    def chime(self):
        """Plays the on cue."""
        self._sound(self.on, "on")

    def _sound(self, samples: np.ndarray, name: str):
        logger.debug("Cue plays: cue={}", name)
        try:
            self._play(samples)
        except Exception as error:
            logger.warning("Cue {} failed: {}", name, error)


def _decode(path: Path, gain_db: float) -> np.ndarray:
    data, rate = soundfile.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    divisor = gcd(SAMPLE_RATE, rate)
    resampled = resample_poly(mono, SAMPLE_RATE // divisor, rate // divisor)
    return np.clip(resampled * 10 ** (gain_db / 20), -1.0, 1.0).astype(np.float32)


def _lowered(samples: np.ndarray) -> np.ndarray:
    stretched = soxr.resample(samples, SAMPLE_RATE, SAMPLE_RATE * 2 ** (DERIVED_SEMITONES / 12))
    return np.clip(stretched, -1.0, 1.0).astype(np.float32)
