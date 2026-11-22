from typing import Protocol

import numpy as np

from jarvis.contracts.events.final_transcript import FinalTranscript


class SpeechInputPort(Protocol):
    """Microphone capture, segmentation and transcription as seen by the turn controller."""

    async def load(self) -> None:
        """Loads the speech recogniser and the voice-activity model."""
        ...

    def open(self) -> None:
        """Opens the microphone."""
        ...

    def set_muted(self, muted: bool) -> None:
        """Drops microphone blocks before VAD while `muted` is true."""
        ...

    def set_echo_listening(self, active: bool) -> None:
        """Marks playback guarded by echo cancellation while `active` is true.

        While `active` is true, speech that passes the foreground gate for `barge_in_ms`
        publishes `VoiceBargeIn` and continues as the owner's utterance.
        """
        ...

    def recent_audio(self, seconds: float) -> np.ndarray:
        """Returns the last `seconds` of the current utterance as 16 kHz float32 samples."""
        ...

    async def transcript(self) -> FinalTranscript:
        """Returns the corrected transcript of the open utterance so far, which stays open."""
        ...

    def close(self, final: FinalTranscript) -> None:
        """Closes the current utterance on `final`, a transcript `transcript()` returned."""
        ...

    async def flush(self) -> FinalTranscript:
        """Closes the current utterance and returns its final transcript."""
        ...

    def abandon(self) -> None:
        """Drops the current utterance."""
        ...
