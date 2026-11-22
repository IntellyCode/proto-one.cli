import numpy as np
from loguru import logger

from jarvis.audio.levels import block_levels, dbfs
from jarvis.audio.noise_floor import NoiseFloor
from jarvis.config.audio_config import AudioConfig


class ForegroundGate:
    """Decides whether speech stands above the room's own background by a margin.

    `hear` adds one block's RMS to the `NoiseFloor` of the last `floor_window_s` seconds, read
    at `floor_percentile`. `admits` takes the audio of a speech span: its level is the
    `segment_level_percentile` of its block levels and its SNR that level minus the floor. The
    span is foreground at a level of `min_speech_dbfs` or more and an SNR of
    `foreground_margin_db` or more. Each decision logs one INFO line with the source, floor, level,
    SNR and verdict. With `foreground_gate` off, every span is admitted.
    """

    def __init__(self, config: AudioConfig):
        self._config = config
        self._floor = NoiseFloor(config.floor_window_s, config.floor_percentile)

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
        logger.info(
            "Foreground {}: {} floor={:.1f} level={:.1f} snr={:.1f}",
            source,
            "foreground" if foreground else "background",
            floor,
            level,
            snr,
        )
        return foreground
