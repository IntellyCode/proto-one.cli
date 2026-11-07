import numpy as np

from jarvis.contracts import Token
from jarvis.turns.prosody_meter import ProsodyMeter
from jarvis.turns.token_classifier import TokenClassifier
from jarvis.turns.turn_features import TurnFeatures

SHORT_UTTERANCE_WORDS = 3
RATE_WINDOW_S = 2.0
WH_OR_AUX = frozenset(
    "what who whom whose where when why how which is are am was were do does did can could will "
    "would shall should may might must have has had".split()
)


class FeatureExtractor:
    """Computes the end-of-turn features of a pause at its onset.

    Words are built from the letter tokens: a token that starts with a space starts a word, and
    punctuation-only tokens join no word, so their timestamps leave word spans unchanged. The
    last token class comes from `TokenClassifier` on every token; pitch and intensity come from
    `ProsodyMeter`.
    """

    def __init__(self, classifier: TokenClassifier, meter: ProsodyMeter):
        self._classifier = classifier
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
            last_token_class=self._classifier.classify(tokens),
            wh_or_aux_question=bool(words) and words[0][0] in WH_OR_AUX,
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


def _words(tokens: list[Token]) -> list[tuple[str, float, float]]:
    words: list[tuple[str, float, float]] = []
    for token in tokens:
        if not any(char.isalnum() for char in token.text):
            continue
        if token.text.startswith(" ") or not words:
            words.append((token.text.strip().lower(), token.start_ts, token.end_ts))
        else:
            text, start, _ = words[-1]
            words[-1] = (text + token.text.strip().lower(), start, token.end_ts)
    return [(text.strip(".,!?;:"), start, end) for text, start, end in words]
