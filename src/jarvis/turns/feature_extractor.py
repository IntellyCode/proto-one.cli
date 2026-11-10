import numpy as np

from jarvis.audio.words import word_groups
from jarvis.contracts import Token
from jarvis.turns.prosody_meter import ProsodyMeter
from jarvis.turns.turn_features import CLOSING_MARKS, TurnFeatures

SHORT_UTTERANCE_WORDS = 3
RATE_WINDOW_S = 2.0


class FeatureExtractor:
    """Computes the end-of-turn features of a pause at its onset.

    Words are built from the letter tokens: a token that starts with a space starts a word, and
    punctuation-only tokens join no word, so their timestamps leave word spans unchanged. The
    closing mark is the entry of `CLOSING_MARKS` that the token text ends with; pitch and
    intensity come from `ProsodyMeter`.
    """

    def __init__(self, meter: ProsodyMeter):
        self._meter = meter

    def at_onset(
        self, tokens: list[Token], audio: np.ndarray, utterance_start_ts: float, vad_stop_ts: float
    ) -> TurnFeatures:
        """Returns the features of the pause that opened at `vad_stop_ts`.

        Args:
            tokens: Raw Parakeet tokens of the latest partial transcript.
            audio: The utterance's 16 kHz samples up to the VAD stop.
            utterance_start_ts: Wall-clock start of the utterance.
            vad_stop_ts: Wall-clock VAD stop that opened the pause.
        """
        words = _words(tokens)
        utterance_s = vad_stop_ts - utterance_start_ts
        pitch_slope, rms_drop = self._meter.measure(audio)
        final_word_ratio = rate_ratio = None
        if words:
            durations = [end - start for _, start, end in words]
            final_word_ratio = durations[-1] / max(float(np.mean(durations)), 1e-3)
            recent = sum(end > vad_stop_ts - RATE_WINDOW_S for _, _, end in words)
            window_s = min(RATE_WINDOW_S, utterance_s)
            rate_ratio = (recent / window_s) / (len(words) / utterance_s)
        return TurnFeatures(
            closing_mark=closing_mark(tokens),
            n_words=len(words),
            utterance_s=utterance_s,
            short_utterance=len(words) <= SHORT_UTTERANCE_WORDS,
            pitch_slope_st_s=pitch_slope,
            rms_drop_db=rms_drop,
            final_word_ratio=final_word_ratio,
            rate_ratio=rate_ratio,
        )

    def warm(self):
        """Compiles the prosody meter."""
        self._meter.warm()


def closing_mark(tokens: list[Token]) -> str | None:
    """Returns the name of the `CLOSING_MARKS` entry that the text of `tokens` ends with."""
    text = "".join(token.text for token in tokens).rstrip()
    return next((name for name, ends in CLOSING_MARKS.items() if text.endswith(ends)), None)


def _words(tokens: list[Token]) -> list[tuple[str, float, float]]:
    words: list[tuple[str, float, float]] = []
    for group in word_groups(tokens):
        letters = [token for token in group if any(char.isalnum() for char in token.text)]
        if not letters:
            continue
        text = "".join(token.text.strip() for token in letters).lower().strip(".,!?;:")
        words.append((text, letters[0].start_ts, letters[-1].end_ts))
    return words
