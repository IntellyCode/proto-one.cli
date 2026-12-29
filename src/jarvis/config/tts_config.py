from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from jarvis.config.paths_config import AbsolutePath


class TtsConfig(BaseModel):
    """Text-to-speech engine, voice and output device settings.

    `engine` is `pocket` for Pocket TTS or `qwen` for Qwen3-TTS. `voice` is the name of a voice
    in Pocket TTS's own voice set. An unset `output_device` uses the system default output.
    `pocket_volume_db` and `qwen_volume_db` are the gains, in signed decibels, applied to every
    sample of Pocket TTS and of Qwen3-TTS before playback; 0 plays the engine's samples as
    synthesised. The Qwen engine loads the model folder `qwen_model`, a property naming
    `qwen_small_model` when `qwen_size` is `small` and `qwen_large_model` when it is `large`, and
    clones the voice `qwen_voice` of the folder `voices_dir`, whose clip is `<qwen_voice>.wav`
    and whose words are `<qwen_voice>.txt`. Each voice of `voices_dir` also holds `<name>.md`,
    the description that made it.
    """

    engine: Literal["pocket", "qwen"]
    voice: str
    output_device: int | str | None
    pocket_volume_db: float
    qwen_volume_db: float
    qwen_size: Literal["small", "large"]
    qwen_small_model: AbsolutePath
    qwen_large_model: AbsolutePath
    voices_dir: AbsolutePath
    qwen_voice: str

    @property
    def qwen_model(self) -> Path:
        """The model folder of the configured `qwen_size`."""
        return self.qwen_small_model if self.qwen_size == "small" else self.qwen_large_model
