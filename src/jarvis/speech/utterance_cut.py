import re

from jarvis.contracts import PlaybackCut
from jarvis.contracts.records.playback_cut import words_heard
from jarvis.speech.clause_state import ClauseState
from jarvis.speech.joined_text import joined_text

WORD = re.compile(r"\S+")


def utterance_cut(
    utterance_id: str,
    texts: list[str],
    states: list[ClauseState],
    fed: bool,
    chars_per_s: float,
    speech_ids: list[str | None],
) -> PlaybackCut | None:
    """Returns where the utterance stopped, or None when it played whole or before its audio.

    The finished clauses are heard whole and the first unfinished clause contributes its heard
    words; every later clause is unheard. A sealed clause credits the words `words_heard` counts
    for its fraction played. An unsealed clause credits the words that end within its played
    seconds times `chars_per_s`, the speaking rate of the engine. When every clause is finished
    and `fed` is false, the cut names the last clause with no speech id and lists the speech ids
    of the finished clauses as `played_ids`.
    The answer is None when every clause is finished and `fed` is true, and when every clause
    reads 0.0.

    Args:
        utterance_id: The utterance the clauses belong to.
        texts: The texts of its clauses, in spoken order, each ending in the written whitespace
            that follows it, so a paragraph break closes its clause.
        states: The player's state of each clause, in the order of `texts`.
        fed: Whether the utterance's feed has ended.
        chars_per_s: Characters of spoken text per second of audio for the engine in use.
        speech_ids: The speech id of each clause, in the order of `texts`; the cut carries the
            id of the cut clause and the played words of that id's clauses.
    """
    if not any(state.fraction > 0.0 for state in states):
        return None
    index = next((i for i, state in enumerate(states) if not state.finished), None)
    if index is None:
        if fed:
            return None
        return PlaybackCut(
            utterance_id=utterance_id,
            clause_index=len(texts) - 1,
            clause_text=texts[-1].strip(),
            fraction_played=states[-1].fraction,
            spoken_prefix=joined_text(texts),
            played_ids=list(dict.fromkeys(i for i in speech_ids if i is not None)),
        )
    state = states[index]
    text = texts[index]
    if state.sealed:
        words = text.split()
        heard = words[: words_heard(state.fraction, len(words), False)]
    else:
        heard = _words_within(text, state.played_s * chars_per_s)
    whole = list(texts[:index])
    speech_id = speech_ids[index]
    own = [text for text, id_ in zip(texts[:index], speech_ids, strict=False) if id_ == speech_id]
    return PlaybackCut(
        utterance_id=utterance_id,
        clause_index=index,
        clause_text=text.strip(),
        fraction_played=state.fraction,
        spoken_prefix=joined_text([*whole, *heard]),
        unsealed=not state.sealed,
        speech_id=speech_id,
        speech_prefix="" if speech_id is None else joined_text([*own, *heard]),
    )


def _words_within(text: str, chars: float) -> list[str]:
    """Returns the words of `text` that end within the first `chars` characters."""
    return [word.group() for word in WORD.finditer(text) if word.end() <= chars]
