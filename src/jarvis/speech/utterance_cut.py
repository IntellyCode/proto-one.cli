import re

from jarvis.contracts import PlaybackCut
from jarvis.contracts.records.playback_cut import words_heard
from jarvis.speech.clause_state import ClauseState

WORD = re.compile(r"\S+")


def utterance_cut(
    utterance_id: str,
    texts: list[str],
    states: list[ClauseState],
    fed: bool,
    chars_per_s: float,
) -> PlaybackCut | None:
    """Returns where the utterance stopped, or None when it played whole or before its audio.

    The finished clauses are heard whole and the first unfinished clause contributes its heard
    words; every later clause is unheard. A sealed clause credits the words `words_heard` counts
    for its fraction played. An unsealed clause credits the words that end within its played
    seconds times `chars_per_s`, the speaking rate of the engine. When every clause is finished
    and `fed` is false, the clause still to come is unheard and the cut names the last clause.
    The answer is None when every clause is finished and `fed` is true, and when every clause
    reads 0.0.

    Args:
        utterance_id: The utterance the clauses belong to.
        texts: The texts of its clauses, in spoken order.
        states: The player's state of each clause, in the order of `texts`.
        fed: Whether the utterance's feed has ended.
        chars_per_s: Characters of spoken text per second of audio for the engine in use.
    """
    if not any(state.fraction > 0.0 for state in states):
        return None
    index = next((i for i, state in enumerate(states) if not state.finished), None)
    if index is None:
        if fed:
            return None
        index = len(texts) - 1
    state = states[index]
    text = texts[index]
    if state.sealed:
        words = text.split()
        heard = words[: words_heard(state.fraction, len(words), False)]
    else:
        heard = _words_within(text, state.played_s * chars_per_s)
    whole = list(texts[:index])
    return PlaybackCut(
        utterance_id=utterance_id,
        clause_index=index,
        clause_text=text,
        fraction_played=state.fraction,
        spoken_prefix=" ".join([*whole, *heard]),
        unsealed=not state.sealed,
    )


def _words_within(text: str, chars: float) -> list[str]:
    """Returns the words of `text` that end within the first `chars` characters."""
    return [word.group() for word in WORD.finditer(text) if word.end() <= chars]
