from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, NonNegativeInt, PositiveFloat

from jarvis.config.paths_config import AbsolutePath


class TtsConfig(BaseModel):
    """Text-to-speech engine, voice and output device settings.

    `engine` is `pocket` for Pocket TTS or `qwen` for Qwen3-TTS. `voice` is the name of a voice
    in Pocket TTS's own voice set. An unset `output_device` uses the system default output.
    `frames_after_eos` is the number of trailing frames, at 12.5 per second, generated after end
    of speech in each clause; unset uses the engine's default. `pocket_volume_db` and
    `qwen_volume_db` are the gains, in signed decibels, applied to every sample of Pocket TTS and
    of Qwen3-TTS before playback; 0 plays the engine's samples as synthesised. The Qwen engine
    loads the model folder `qwen_model`, a property naming `qwen_small_model` when `qwen_size` is
    `small` and `qwen_large_model` when it is `large`, clones the voice `qwen_voice` of the
    folder `voices_dir`, whose clip is `<qwen_voice>.wav` and whose words are `<qwen_voice>.txt`,
    and streams one chunk per `qwen_streaming_interval_s` seconds of audio. `qwen_lead_ms` is the
    audio a Qwen clause buffers before it plays and again after it runs dry. `blocksize` is at
    least 48, the samples of one clip-edge fade. Each voice of `voices_dir` also holds
    `<name>.md`, the description that made it.
    """

    engine: Literal["pocket", "qwen"]
    voice: str
    output_device: int | str | None
    blocksize: int = Field(ge=48)
    frames_after_eos: int | None
    pocket_volume_db: float
    qwen_volume_db: float
    qwen_size: Literal["small", "large"]
    qwen_small_model: AbsolutePath
    qwen_large_model: AbsolutePath
    voices_dir: AbsolutePath
    qwen_voice: str
    qwen_streaming_interval_s: PositiveFloat
    qwen_lead_ms: NonNegativeInt = 300

    @property
    def qwen_model(self) -> Path:
        """The model folder of the configured `qwen_size`."""
        return self.qwen_small_model if self.qwen_size == "small" else self.qwen_large_model
