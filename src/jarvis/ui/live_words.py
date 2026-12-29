import re
from dataclasses import dataclass

from jarvis.contracts import Correction, PartialTranscript

WORD = re.compile(r"\s*\S+")


@dataclass(frozen=True)
class LiveWords:
    """The words of an open utterance as the speech-to-text transcribes them.

    Attributes:
        text: The transcript so far.
        corrections: The spans of `text` the lexicon replaced.
        start_ts: When its first word started, None without word times.
    """

    text: str
    corrections: list[Correction]
    start_ts: float | None

    @classmethod
    def since(cls, partial: PartialTranscript, until: float | None) -> "LiveWords | None":
        """Returns the words of `partial` that start at or after `until`, None when none do.

        Args:
            partial: The latest partial transcript of the utterance.
            until: The end time of the words already on the screen, None to keep them all.
        """
        text, words, corrections = partial.text, partial.words, partial.corrections
        cut = 0
        index = 0
        while until is not None and index < len(words) and words[index].start_ts < until:
            start = words[index].start_ts
            correction = next((c for c in corrections if c.start_ts == start), None)
            if correction is None:
                match = WORD.match(text, cut)
                cut = len(text) if match is None else match.end()
                index += 1
                continue
            stop = text.find(" ", correction.end)
            cut = len(text) if stop < 0 else stop
            before = index
            while index < len(words) and words[index].end_ts <= correction.end_ts:
                index += 1
            index = max(index, before + 1)
        rest = text[cut:].lstrip()
        if not rest:
            return None
        offset = len(text) - len(rest)
        kept = [
            item.model_copy(update={"start": max(item.start - offset, 0), "end": item.end - offset})
            for item in corrections
            if item.end > offset
        ]
        return cls(rest, kept, words[index].start_ts if index < len(words) else None)
