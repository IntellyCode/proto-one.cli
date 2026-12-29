from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.speech.speech_output import SpeechOutput

__all__ = ["SpeechOutput"]


def __getattr__(name: str):
    if name == "SpeechOutput":
        from jarvis.speech.speech_output import SpeechOutput

        return SpeechOutput
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
