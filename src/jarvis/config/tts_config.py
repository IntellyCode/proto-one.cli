from pydantic import BaseModel


class TtsConfig(BaseModel):
    """Text-to-speech engine, voice, output device and clause chunking settings.

    `voice` is a Pocket TTS voice name or a WAV path for cloning. An unset `output_device` uses
    the system default output. `frames_after_eos` is the number of trailing frames, at 12.5 per
    second, generated after end of speech in each clause; unset uses the engine's default.
    """

    engine: str
    voice: str
    output_device: int | str | None
    blocksize: int
    clause_min_words: int
    clause_deadline_ms: int
    frames_after_eos: int | None
