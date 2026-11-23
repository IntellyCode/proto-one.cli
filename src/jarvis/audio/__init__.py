from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.audio.speech_input import SpeechInput

__all__ = ["SpeechInput"]


def __getattr__(name: str):
    if name == "SpeechInput":
        from jarvis.audio.speech_input import SpeechInput

        return SpeechInput
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
