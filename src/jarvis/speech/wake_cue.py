from collections.abc import Callable
from math import gcd
from pathlib import Path

import numpy as np
import soundfile
from loguru import logger
from scipy.signal import resample_poly

from jarvis.bus import EventBus
from jarvis.contracts import ListeningChanged, WorkerNotice
from jarvis.speech.audio_player import SAMPLE_RATE


class WakeCue:
    """The short sound that tells the owner the name has opened the closed listening gate.

    The constructor decodes the file at `path` once: it averages the channels to mono, resamples
    to the player's 24 kHz, scales by `gain_db` decibels and clips to [-1, 1]. `run()` follows
    `ListeningChanged` and `WorkerNotice` on `bus` and calls `play` with the samples for each
    event that opens the gate by the name and for each `owner_message` notice.
    """

    def __init__(
        self,
        path: Path,
        gain_db: float,
        bus: EventBus,
        play: Callable[[np.ndarray], None],
    ):
        self._bus = bus
        self._play = play
        data, rate = soundfile.read(path, dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        divisor = gcd(SAMPLE_RATE, rate)
        resampled = resample_poly(mono, SAMPLE_RATE // divisor, rate // divisor)
        self.samples = np.clip(resampled * 10 ** (gain_db / 20), -1.0, 1.0).astype(np.float32)

    async def run(self):
        """Plays the cue at every opening of the gate by the name and every owner message.

        A failed play logs a warning and the task goes on.
        """
        subscription = self._bus.subscribe(ListeningChanged, WorkerNotice)
        try:
            async for event in subscription:
                if isinstance(event, WorkerNotice):
                    opens = event.kind == "owner_message"
                else:
                    opens = not event.muted and event.reason == "name"
                if opens:
                    logger.info("Wake cue plays")
                    try:
                        self._play(self.samples)
                    except Exception as error:
                        logger.warning("Wake cue failed: {}", error)
        finally:
            subscription.close()
