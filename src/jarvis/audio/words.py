"""Conversion of Parakeet sub-word tokens into wall-clock words and tokens."""

from collections.abc import Sequence
from typing import Protocol

from parakeet_mlx.alignment import AlignedToken

from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


class _Token(Protocol):
    text: str


def word_groups[TOKEN: _Token](tokens: Sequence[TOKEN]) -> list[list[TOKEN]]:
    """Groups sub-word tokens into words.

    A token that holds a letter and starts with a space opens a word, and the first letter token
    opens a word when none is open. A token of punctuation or whitespace only joins the current
    word, and a punctuation token never opens a word; leading punctuation joins the first word.

    Args:
        tokens: The sub-word tokens in order.

    Returns:
        Each word's tokens in order.
    """
    groups: list[list[TOKEN]] = []
    leading: list[TOKEN] = []
    for token in tokens:
        if _opens_word(token, bool(groups)):
            groups.append([*leading, token])
            leading = []
        elif groups:
            groups[-1].append(token)
        else:
            leading.append(token)
    return groups


def words_from_tokens(tokens: Sequence[AlignedToken], origin_ts: float) -> list[Word]:
    """Joins sub-word tokens into words, each carrying the mean confidence of its tokens.

    A word's `end_ts` is the end of its last letter token.

    Args:
        tokens: Parakeet tokens with `start` and `end` in seconds from the utterance start.
        origin_ts: Wall-clock time of the utterance start.

    Returns:
        The words with wall-clock `start_ts`, `end_ts` and `confidence`.
    """
    return [_word(group, origin_ts) for group in word_groups(tokens)]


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


def _opens_word(token: _Token, word_open: bool) -> bool:
    return _has_letters(token) and (token.text.startswith(" ") or not word_open)


def _word(group: list[AlignedToken], origin_ts: float) -> Word:
    letters = [token for token in group if _has_letters(token)] or group
    return Word(
        text="".join(token.text for token in group).strip(),
        start_ts=origin_ts + group[0].start,
        end_ts=origin_ts + letters[-1].end,
        confidence=sum(token.confidence for token in group) / len(group),
    )


def _has_letters(token: _Token) -> bool:
    return any(character.isalnum() for character in token.text)
