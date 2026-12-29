import numpy as np
from loguru import logger

from jarvis.audio.levels import block_levels, dbfs
from jarvis.audio.noise_floor import NoiseFloor
from jarvis.config.audio_config import AudioConfig

FLOOR_WINDOW_S = 10.0
"""The room sound outside playback and utterances the noise floor is taken from, in seconds."""

FLOOR_PERCENTILE = 50
"""The percentile of the block levels that stands for the room's noise floor."""

SEGMENT_LEVEL_PERCENTILE = 90
"""The percentile of a speech span's block levels that stands for its level."""


class ForegroundGate:
    """Decides whether speech stands above the room's own background by a margin.

    `hear` adds one block's RMS to the `NoiseFloor` of the last `FLOOR_WINDOW_S` seconds, read
    at `FLOOR_PERCENTILE`. `admits` takes the audio of a speech span: its level is the
    `SEGMENT_LEVEL_PERCENTILE` of its block levels and its SNR that level minus the floor. The
    span is foreground at a level of `min_speech_dbfs` or more and an SNR of
    `foreground_margin_db` or more. Each decision logs one DEBUG line with the source, floor, level,
    SNR and verdict.
    """

    def __init__(self, config: AudioConfig):
        self._config = config
        self._floor = NoiseFloor(FLOOR_WINDOW_S, FLOOR_PERCENTILE)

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
        floor = self._floor.level
        level = float(np.percentile(block_levels(samples), SEGMENT_LEVEL_PERCENTILE))
        snr = level - floor
        audible = level >= config.min_speech_dbfs
        foreground = audible and snr >= config.foreground_margin_db
        logger.debug(
            "Foreground check: source={} admitted={} floor={:.1f} level={:.1f} snr={:.1f} "
            "margin_db={:.1f} min_dbfs={:.1f}",
            source,
            foreground,
            floor,
            level,
            snr,
            config.foreground_margin_db,
            config.min_speech_dbfs,
        )
        return foreground
