import threading
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

import numpy as np

from jarvis.contracts import ClauseStarted, PlaybackChanged

CHUNK = 480
SINE = (0.1 * np.sin(2 * np.pi * 440 * np.arange(CHUNK) / 24_000)).astype(np.float32)


class FakeEngine:
    """Synthesises one 480-sample sine chunk per word and records every call and its thread."""

    def __init__(self, voice: str, frames_after_eos: int | None):
        self.voice = voice
        self.frames_after_eos = frames_after_eos
        self.threads: list[str] = []
        self.texts: list[str] = []
        self.stops: list[threading.Event] = []
        self.finished = 0

    def load(self) -> None:
        """Records the loading thread."""
        self.threads.append(threading.current_thread().name)

    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Yields one sine chunk per word of `text` while `stop` is clear."""
        self.threads.append(threading.current_thread().name)
        self.texts.append(text)
        self.stops.append(stop)
        for _ in text.split():
            if stop.is_set():
                return
            yield SINE
        self.finished += 1


class FakeStream:
    """An output stream whose callback the test calls block by block."""

    def __init__(self, callback: Callable[..., None], **kwargs: Any):
        self.callback = callback
        self.kwargs = kwargs
        self.started = False
        self.closed = False

    def start(self) -> None:
        """Marks the stream started."""
        self.started = True

    def close(self) -> None:
        """Marks the stream closed."""
        self.closed = True


class ImmediateLoop:
    """A loop whose thread-safe hand-off runs the callable at once."""

    def call_soon_threadsafe(self, callback: Callable[..., None], *args: Any) -> None:
        """Runs `callback(*args)`."""
        callback(*args)


class RecordingBus:
    """A bus that keeps every published event."""

    def __init__(self):
        self.events: list[Any] = []

    def publish(self, event: Any) -> None:
        """Records `event`."""
        self.events.append(event)

    def edges(self) -> list[bool]:
        """Returns the `playing` flag of every recorded event."""
        return [event.playing for event in self.events if isinstance(event, PlaybackChanged)]

    def clauses(self) -> list[ClauseStarted]:
        """Returns the recorded clause starts."""
        return [event for event in self.events if isinstance(event, ClauseStarted)]


def recording_factory(streams: list[FakeStream]) -> Callable[..., FakeStream]:
    def factory(**kwargs: Any) -> FakeStream:
        streams.append(FakeStream(**kwargs))
        return streams[-1]

    return factory


def pull(stream: FakeStream, frames: int) -> np.ndarray:
    out = np.full((frames, 1), np.nan, np.float32)
    stream.callback(out, frames, None, None)
    return out[:, 0]


async def deltas(*texts: str) -> AsyncIterator[str]:
    for text in texts:
        yield text
