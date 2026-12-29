from collections.abc import Callable, Sequence
from concurrent.futures import Future
from typing import Protocol

import numpy as np

from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.weights import Weights
from jarvis.contracts.records.word import Word

OnPartial = Callable[[str, list[Word], list[Token], float], None]
"""Takes the running text, words, tokens and the time of the last sample they cover."""


class Recognizer(Protocol):
    """Speech to text over 16 kHz float32 audio: a stream per utterance and batch passes.

    Times are wall-clock seconds. The engine runs its work on its own thread, in call order.
    """

    @property
    def weights(self) -> Weights:
        """The model files the engine runs on."""
        ...

    @property
    def timed_s(self) -> float:
        """The stream length in seconds over which partial word times hold the utterance clock."""
        ...

    def start(self, on_partial: OnPartial) -> None:
        """Loads the model, blocking; `on_partial` runs on the engine's thread."""
        ...

    def stop(self) -> None:
        """Ends the engine's thread; a call before `start` returns."""
        ...

    def begin(self, utterance_id: str, start_ts: float) -> None:
        """Starts the stream of an utterance whose first sample is at `start_ts`."""
        ...

    def feed(self, audio: np.ndarray) -> None:
        """Appends audio to the stream; partials follow through `on_partial`."""
        ...

    def flush(self) -> None:
        """Pads the pending audio with silence and transcribes it."""
        ...

    def drain(self) -> None:
        """Transcribes the pending audio at its own length."""
        ...

    def batch(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]] = (),
    ) -> Future[list[Token]]:
        """Queues one pass on `audio`; the next `begin` or `abandon` cancels it."""
        ...

    def final(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]] = (),
    ) -> Future[FinalTranscript]:
        """Queues the pass on utterance audio that gives its transcript."""
        ...

    def abandon(self) -> None:
        """Drops the current utterance and its queued partials."""
        ...
