"""The computer a scenario runs on: the real engines over stand-in models, and fake drivers."""

from jarvis.audio.streaming_transcriber import PARAKEET_DIR, StreamingTranscriber
from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine
from tests.rig.vectors import Vectors


class Desk:
    """Plays the clipboard and the typer: keeps what was put, pasted and typed, in order."""

    def __init__(self):
        self.done: list[tuple[str, str]] = []

    def put(self, *args):
        """The clipboard's `put(text)`."""
        self.done.append(("clipboard", args[0]))

    async def paste(self, text: str):
        """The transcription's paste."""
        self.done.append(("paste", text))

    async def put_front(self, text: str) -> str:
        """The screen tools' typing."""
        self.done.append(("type", text))
        return "Typed."

    async def copy(self, text: str):
        """The screen tools' copy."""
        self.done.append(("copy", text))


def computer(config: JarvisConfig, **drivers) -> Machine:
    """Returns a `Machine` with the speech engines, the embedder and one `Desk`; `drivers` win."""
    audio, desk = config.audio, Desk()
    recognizer = StreamingTranscriber(
        config.paths.models_dir / PARAKEET_DIR,
        audio.stt_chunk_s,
        audio.stt_context,
        window_s=audio.final_window_s,
        overlap_s=audio.final_overlap_s,
    )
    fields = {"recognizer": recognizer, "embedder": Vectors(), "clipboard": desk, "typer": desk}
    return Machine(**fields | drivers)
