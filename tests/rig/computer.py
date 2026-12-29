"""The computer a scenario runs on: the real engines over stand-in models, and fake drivers."""

from pathlib import Path

from jarvis.audio.streaming_transcriber import PARAKEET_DIR, StreamingTranscriber
from jarvis.config import JarvisConfig
from jarvis.contracts import TranscriptionToggleRequested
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


class Keys:
    """Plays the global keys: `press` publishes what a key press publishes."""

    def __init__(self):
        self.bus = None
        self.bound: dict[str, str] = {}
        self.on_failed = None
        self.started = self.closed = False

    def __call__(self, bus, keys, on_failed):
        """The keys factory."""
        self.bus, self.bound, self.on_failed = bus, keys, on_failed
        return self

    async def start(self):
        """Registers nothing."""
        self.started = True

    async def close(self):
        """Records the close."""
        self.closed = True

    def press(self):
        """The transcribe key."""
        self.bus.publish(TranscriptionToggleRequested(ts=0.0))


class Badge:
    """Plays the badge and keeps the states it showed."""

    def __init__(self):
        self.states: list[str] = []
        self.closed = False

    def __call__(self, position_file: Path):
        """The badge factory."""
        return self

    async def start(self):
        """Shows nothing yet."""

    def state(self, name: str):
        """Keeps the state."""
        self.states.append(name)

    def level(self, rms: float):
        """Draws nothing."""

    async def close(self):
        """Records the close."""
        self.closed = True


def computer(config: JarvisConfig, **drivers) -> Machine:
    """Returns a `Machine` with the speech engines, the embedder and one `Desk`; `drivers` win."""
    desk = Desk()
    recognizer = StreamingTranscriber(config.paths.models_dir / PARAKEET_DIR)
    fields = {"recognizer": recognizer, "embedder": Vectors(), "clipboard": desk, "typer": desk}
    return Machine(**fields | drivers)
