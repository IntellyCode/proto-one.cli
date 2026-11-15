from jarvis.contracts import PlaybackCut
from jarvis.contracts.records.playback_cut import words_heard
from jarvis.speech.clause_state import ClauseState


def utterance_cut(
    utterance_id: str, texts: list[str], states: list[ClauseState], fed: bool
) -> PlaybackCut | None:
    """Returns where the utterance stopped, or None when it played whole or before its audio.

    The finished clauses are heard whole and the first unfinished clause contributes the words
    `words_heard` credits it; every later clause is unheard. When every clause is finished and
    `fed` is false, the clause still to come is unheard and the cut names the last clause. The
    answer is None when every clause is finished and `fed` is true, and when every clause reads
    0.0.

    Args:
        utterance_id: The utterance the clauses belong to.
        texts: The texts of its clauses, in spoken order.
        states: The player's state of each clause, in the order of `texts`.
        fed: Whether the utterance's feed has ended.
    """
    if not any(state.fraction > 0.0 for state in states):
        return None
    index = next((i for i, state in enumerate(states) if not state.finished), None)
    if index is None:
        if fed:
            return None
        index = len(texts) - 1
    state = states[index]
    words = texts[index].split()
    heard = words[: words_heard(state.fraction, len(words), not state.sealed)]
    whole = list(texts[:index])
    return PlaybackCut(
        utterance_id=utterance_id,
        clause_index=index,
        clause_text=texts[index],
        fraction_played=state.fraction,
        spoken_prefix=" ".join([*whole, *heard]),
        unsealed=not state.sealed,
    )
