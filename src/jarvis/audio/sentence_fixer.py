import numpy as np

from jarvis.audio.streaming_transcriber import MIN_SILENCE_S
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word

SENTENCE_MARKS = (".", "?", "!")
MIN_GAP_S = 0.1


class SentenceFixer:
    """The fixed sentences of the open utterance, in order, and where the next one ends.

    Each fixed sentence is the `FinalTranscript` of a batch pass over its own audio, which runs
    from the end of the sentence before it, or the utterance start, to its cut. `end_ts` is the
    cut that ends the latest fixed sentence. `cut()` places the next cut in the middle of the
    inter-word gap of at least `MIN_GAP_S` after the latest sentence-final word that another word
    follows, and `silence_cut()` places it in the middle of the latest non-speech stretch of at
    least `MIN_SILENCE_S`. `running()` joins the fixed sentences with the live words of the audio
    after them, and `join()` joins passes into one transcript.
    """

    def __init__(self):
        self.sentences: list[FinalTranscript] = []

    @property
    def end_ts(self) -> float | None:
        """The cut that ends the latest fixed sentence, or None before the first."""
        return self.sentences[-1].t_end if self.sentences else None

    def fix(self, sentence: FinalTranscript):
        """Keeps `sentence`, the pass over the audio from `end_ts` to its cut, as fixed."""
        self.sentences.append(sentence)

    def cut(self, words: list[Word]) -> float | None:
        """Returns the midpoint of the gap after the latest sentence mark that a word follows.

        `words` are the live words after `end_ts`. A word ending in `.`, `?` or `!` carries a
        sentence mark, and its gap runs to the next word's start. Returns None when no such gap
        lasts `MIN_GAP_S`, or when the gap lies at or before `end_ts`.
        """
        for index in range(len(words) - 2, -1, -1):
            end_ts, next_ts = words[index].end_ts, words[index + 1].start_ts
            if words[index].text.endswith(SENTENCE_MARKS) and next_ts - end_ts >= MIN_GAP_S:
                cut_ts = (end_ts + next_ts) / 2
                if self.end_ts is not None and cut_ts <= self.end_ts:
                    return None
                return cut_ts
        return None

    def silence_cut(self, silences: list[tuple[float, float]], start_ts: float) -> float | None:
        """Returns the midpoint of the latest stretch of `silences` after `start_ts`.

        `silences` are `(start_ts, end_ts)` stretches in time order; a stretch qualifies when
        it lasts `MIN_SILENCE_S` after `start_ts`. Returns None when none qualifies.
        """
        for start, end in reversed(silences):
            start = max(start, start_ts)
            if end - start >= MIN_SILENCE_S:
                return (start + end) / 2
        return None

    def running(
        self, text: str, words: list[Word], tokens: list[Token]
    ) -> tuple[str, list[Word], list[Token]]:
        """Returns the fixed sentences joined with the live `text`, `words` and `tokens`."""
        texts = [sentence.raw_text for sentence in self.sentences if sentence.raw_text]
        return (
            " ".join([*texts, text.strip()] if text.strip() else texts),
            [word for sentence in self.sentences for word in sentence.words] + words,
            [token for sentence in self.sentences for token in sentence.tokens] + tokens,
        )

    def clear(self):
        """Drops the fixed sentences."""
        self.sentences = []

    @staticmethod
    def join(parts: list[FinalTranscript]) -> FinalTranscript:
        """Returns `parts`, consecutive passes of one utterance, as one raw transcript.

        The text joins the parts' raw texts; the words and tokens follow in order; the span runs
        from the first part's start to the last part's end.
        """
        last = parts[-1]
        tokens = [token for part in parts for token in part.tokens]
        text = " ".join(part.raw_text for part in parts if part.raw_text)
        return last.model_copy(
            update={
                "text": text,
                "raw_text": text,
                "words": [word for part in parts for word in part.words],
                "tokens": tokens,
                "corrections": [],
                "t_start": parts[0].t_start,
                "mean_confidence": float(np.mean([token.confidence for token in tokens]))
                if tokens
                else None,
            }
        )
