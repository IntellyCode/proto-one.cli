from jarvis.contracts import FinalTranscript, Word
from jarvis.turns.final_words import line_of, normalised


def final(*heard: tuple[str, float]) -> FinalTranscript:
    """Returns the transcript of the words `heard`, each with its mean token confidence."""
    words = [
        Word(text=text, start_ts=index, end_ts=index + 0.5, confidence=confidence)
        for index, (text, confidence) in enumerate(heard)
    ]
    text = " ".join(word.text for word in words)
    return FinalTranscript(
        ts=10.0,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words,
        tokens=[],
        corrections=[],
        t_start=0.0,
        t_end=10.0,
        mean_confidence=0.9,
    )


def test_the_line_names_the_words_below_the_confidence_without_their_marks():
    line = line_of(final(("Book", 0.9), ("Kim,", 0.2), ("...", 0.1), ("today.", 0.5)), 0.5)
    assert (line.text, line.typed, line.unsure) == ("Book Kim, ... today.", False, ["Kim"])


def test_words_compare_by_their_letters_and_digits():
    assert normalised(final(("Remind", 0.9), ("me,", 0.9))) == ["remind", "me"]
