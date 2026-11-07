"""Conversion of Parakeet sub-word tokens into wall-clock words and tokens."""

from collections.abc import Sequence

from parakeet_mlx.alignment import AlignedToken

from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


def words_from_tokens(tokens: Sequence[AlignedToken], origin_ts: float) -> list[Word]:
    """Joins sub-word tokens into words; a letter token that starts with a space starts a word.

    A token of punctuation only joins the text of the current word and leaves its `end_ts` at the
    end of its last letter token.

    Args:
        tokens: Parakeet tokens with `start` and `end` in seconds from the utterance start.
        origin_ts: Wall-clock time of the utterance start.

    Returns:
        The words with wall-clock `start_ts` and `end_ts`.
    """
    groups: list[list[AlignedToken]] = []
    for token in tokens:
        if not groups or (token.text.startswith(" ") and _has_letters(token)):
            groups.append([token])
        else:
            groups[-1].append(token)
    return [_word(group, origin_ts) for group in groups]


def tokens_from_aligned(tokens: Sequence[AlignedToken], origin_ts: float) -> list[Token]:
    """Returns every Parakeet token with wall-clock times and its confidence.

    Args:
        tokens: Parakeet tokens with `start` and `end` in seconds from the utterance start.
        origin_ts: Wall-clock time of the utterance start.
    """
    return [
        Token(
            text=token.text,
            start_ts=origin_ts + token.start,
            end_ts=origin_ts + token.end,
            confidence=token.confidence,
        )
        for token in tokens
    ]


def _word(group: list[AlignedToken], origin_ts: float) -> Word:
    letters = [token for token in group if _has_letters(token)] or group
    return Word(
        text="".join(token.text for token in group).strip(),
        start_ts=origin_ts + group[0].start,
        end_ts=origin_ts + letters[-1].end,
    )


def _has_letters(token: AlignedToken) -> bool:
    return any(character.isalnum() for character in token.text)
