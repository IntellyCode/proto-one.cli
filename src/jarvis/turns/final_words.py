import re

from jarvis.contracts import FinalTranscript, Line

LETTERS = re.compile(r"[\w'’-]+")


def line_of(final: FinalTranscript | str, unsure_confidence: float) -> Line:
    """Returns the speech line of `final`.

    Args:
        final: The transcript of the utterance, or a typed line.
        unsure_confidence: The mean token confidence, 0 to 1, below which a word is unsure.
    """
    if isinstance(final, str):
        return Line(text=final, typed=True)
    heard = [(" ".join(LETTERS.findall(word.text)), word.confidence) for word in final.words]
    unsure = [word for word, confidence in heard if word and confidence < unsure_confidence]
    return Line(text=final.text, unsure=unsure)


def normalised(final: FinalTranscript) -> list[str]:
    """Returns the words of `final` lower-cased and stripped to their letters and digits."""
    return [re.sub(r"\W", "", word.text.lower()) for word in final.words]
