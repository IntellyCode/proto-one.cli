from collections.abc import Callable

import numpy as np
from loguru import logger

from jarvis.audio.levels import block_levels, dbfs
from jarvis.audio.noise_floor import NoiseFloor
from jarvis.config.audio_config import AudioConfig

OwnerMatch = Callable[[np.ndarray], tuple[float, bool] | None]


class ForegroundGate:
    """Decides whether speech stands above the room's own background by a margin.

    `hear` adds one block's RMS to the `NoiseFloor` of the last `floor_window_s` seconds, read
    at `floor_percentile`. `admits` takes the audio of a speech span: its level is the
    `segment_level_percentile` of its block levels and its SNR that level minus the floor. The
    span is foreground at a level of `min_speech_dbfs` or more and an SNR of
    `foreground_margin_db` or more. A span that clears `min_speech_dbfs` and `owner_margin_db`
    goes to `owner_match`, which returns the cosine to the owner's voice and whether it reaches
    the owner's known floor, or None while the owner has no voice profile; the owner's voice
    is foreground. Each decision logs one INFO line with the source, floor, level, SNR, owner
    score and verdict. With `foreground_gate` off, every span is admitted.
    """

    def __init__(self, config: AudioConfig, owner_match: OwnerMatch | None):
        self._config = config
        self._floor = NoiseFloor(config.floor_window_s, config.floor_percentile)
        self._owner_match = owner_match

    def hear(self, rms: float):
        """Adds the level of one microphone block of RMS `rms` to the floor."""
        self._floor.add(dbfs(rms))

    def admits(self, samples: np.ndarray, source: str) -> bool:
        """Returns whether the speech in 16 kHz float32 `samples` is foreground.

        Args:
            samples: The audio of the speech span.
            source: The path that asks, named in the log line.
        """
        config = self._config
        if not config.foreground_gate:
            return True
        floor = self._floor.level
        level = float(np.percentile(block_levels(samples), config.segment_level_percentile))
        snr = level - floor
        audible = level >= config.min_speech_dbfs
        foreground = audible and snr >= config.foreground_margin_db
        owner = None
        if (
            audible
            and not foreground
            and snr >= config.owner_margin_db
            and self._owner_match is not None
        ):
            owner = self._owner_match(samples)
            foreground = owner is not None and owner[1]
        logger.info(
            "Foreground {}: {} floor={:.1f} level={:.1f} snr={:.1f} owner={}",
            source,
            "foreground" if foreground else "background",
            floor,
            level,
            snr,
            "-" if owner is None else f"{owner[0]:.2f}",
        )
        return foreground
