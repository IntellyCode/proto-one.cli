from typing import Literal

from pydantic import BaseModel, PositiveFloat

from jarvis.config.paths_config import AbsolutePath


class TtsConfig(BaseModel):
    """Text-to-speech engine, voice and output device settings.

    `engine` is `pocket` for Pocket TTS or `qwen` for Qwen3-TTS. `voice` is a Pocket TTS voice
    name or a WAV path for cloning. An unset `output_device` uses the system default output.
    `frames_after_eos` is the number of trailing frames, at 12.5 per second, generated after end
    of speech in each clause; unset uses the engine's default. `pocket_volume_db` and
    `qwen_volume_db` are the gains, in signed decibels, applied to every sample of Pocket TTS and
    of Qwen3-TTS before playback; 0 plays the engine's samples as synthesised. The Qwen engine
    loads the model folder `qwen_model`, clones the voice of the clip `qwen_reference`, whose words
    are `qwen_reference_text`, and streams one chunk per `qwen_streaming_interval_s` seconds of
    audio.
    """

    engine: Literal["pocket", "qwen"]
    voice: str
    output_device: int | str | None
    blocksize: int
    frames_after_eos: int | None
    pocket_volume_db: float
    qwen_volume_db: float
    qwen_model: AbsolutePath
    qwen_reference: AbsolutePath
    qwen_reference_text: str
    qwen_streaming_interval_s: PositiveFloat
