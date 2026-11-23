import difflib
import math
import re

from jarvis.contracts import FinalTranscript, PartialTranscript, Token, Word


def corrected_text(words: list[Word], transcript: FinalTranscript | PartialTranscript) -> str:
    """Returns `words` joined, each corrected span of `transcript` in its corrected form."""
    parts: list[str] = []
    index = 0
    while index < len(words):
        start = words[index].start_ts
        correction = next((c for c in transcript.corrections if c.start_ts == start), None)
        if correction is None:
            parts.append(words[index].text)
            index += 1
            continue
        stop = transcript.text.find(" ", correction.end)
        parts.append(transcript.text[correction.start : None if stop < 0 else stop])
        before = index
        while index < len(words) and words[index].end_ts <= correction.end_ts:
            index += 1
        index = max(index, before + 1)
    return " ".join(parts)


def final_since(final: FinalTranscript, ts: float) -> FinalTranscript:
    """Returns the words of `final` whose midpoint lies at or after `ts` as a transcript.

    The slice carries the text, raw text, tokens and corrections of those words and the utterance
    id of `final`; `t_start` is the start of the first kept word. A slice with no words has
    empty text.
    """
    kept = [word for word in final.words if (word.start_ts + word.end_ts) / 2 >= ts]
    if not kept:
        return final.model_copy(
            update={
                "text": "",
                "raw_text": "",
                "words": [],
                "tokens": [],
                "corrections": [],
                "t_start": ts,
            }
        )
    if len(kept) == len(final.words):
        return final
    text = corrected_text(kept, final)
    corrections = []
    cursor = 0
    for correction in final.corrections:
        if correction.start_ts < kept[0].start_ts:
            continue
        start = text.find(correction.term, cursor)
        if start < 0:
            continue
        cursor = start + len(correction.term)
        corrections.append(correction.model_copy(update={"start": start, "end": cursor}))
    return final.model_copy(
        update={
            "text": text,
            "raw_text": " ".join(word.text for word in kept),
            "words": kept,
            "tokens": _tokens(final.tokens, ts),
            "corrections": corrections,
            "t_start": kept[0].start_ts,
        }
    )


def _tokens(tokens: list[Token], ts: float) -> list[Token]:
    """Returns the tokens whose midpoint lies at or after `ts`; a mark follows its word."""
    kept: list[Token] = []
    word_kept = False
    for token in tokens:
        if any(character.isalnum() for character in token.text):
            word_kept = (token.start_ts + token.end_ts) / 2 >= ts
        if word_kept:
            kept.append(token)
    return kept


def normalised(final: FinalTranscript) -> list[str]:
    """Returns the words of `final` lower-cased and stripped to their letters and digits."""
    return [re.sub(r"\W", "", word.text.lower()) for word in final.words]


def aligned_end(earlier: list[str], later: list[str]) -> int:
    """Returns the index in `later` just after the words that re-transcribe `earlier`.

    The words align by their text, so a word the recogniser moved in time or spelled again stays
    matched to its place; `earlier` words past the last match count as re-transcribed too.
    """
    if not earlier:
        return 0
    matcher = difflib.SequenceMatcher(None, earlier, later, autojunk=False)
    blocks = [block for block in matcher.get_matching_blocks() if block.size]
    if not blocks:
        return 0
    last = blocks[-1]
    return min(len(later), last.b + last.size + (len(earlier) - (last.a + last.size)))


def time_at(final: FinalTranscript, index: int) -> float:
    """Returns the time `final_since` splits `final` at so that word `index` is the first kept."""
    if index <= 0:
        return -math.inf
    if index >= len(final.words):
        return math.inf
    before, after = final.words[index - 1], final.words[index]
    return ((before.start_ts + before.end_ts) / 2 + (after.start_ts + after.end_ts) / 2) / 2
