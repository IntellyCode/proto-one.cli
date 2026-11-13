"""Transcription of long speech in bounded windows."""

from collections.abc import Sequence

import mlx.core as mx
import numpy as np
from loguru import logger
from parakeet_mlx import AlignedResult, BaseParakeet
from parakeet_mlx.audio import get_logmel

from jarvis.audio.words import tokens_from_aligned, word_groups, words_from_tokens
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word


def _drop_trailing_silence(
    audio: np.ndarray,
    start_ts: float,
    sample_rate: int,
    silences: Sequence[tuple[float, float]],
) -> np.ndarray:
    """Returns `audio` without the non-speech stretch that runs to its end, with 0.25 s kept."""
    if not len(audio) or not silences:
        return audio
    end_ts = start_ts + len(audio) / sample_rate
    silence_start, silence_end = silences[-1]
    if end_ts - silence_end > 0.05:
        return audio
    keep_ts = min(silence_start + 0.25, end_ts)
    return audio[: max(round((keep_ts - start_ts) * sample_rate), 1)]


class WindowedPass:
    """Transcribes audio in consecutive windows and joins the results on the utterance clock.

    A window ends at the end of the longest silence that overlaps its second half. When no
    silence overlaps that half, the window ends at `window_s` and the next window starts
    `overlap_s` earlier; the join keeps the earlier window's copy of a word the later window
    repeats. Audio that fits one window takes one pass. Audio that ends in a non-speech stretch
    is trimmed to 0.25 s of that stretch before the pass. `windows` holds the wall-clock span of
    each window from the last run.
    """

    def __init__(self, model: BaseParakeet, sample_rate: int, window_s: float, overlap_s: float):
        self._model = model
        self._sample_rate = sample_rate
        self._window_samples = max(round(window_s * sample_rate), 1)
        self._overlap_samples = min(
            max(round(overlap_s * sample_rate), 0), self._window_samples - 1
        )
        self.windows: list[tuple[float, float]] = []

    def run(
        self,
        audio: np.ndarray,
        start_ts: float,
        silences: Sequence[tuple[float, float]] = (),
    ) -> tuple[str, list[Word], list[Token]]:
        """Returns the text, words and tokens of `audio`, whose first sample is at `start_ts`.

        Args:
            audio: The utterance audio at the pass's sample rate.
            start_ts: Wall-clock time of the first sample.
            silences: Non-speech stretches inside `audio`, as `(start_ts, end_ts)` pairs on the
                same clock.

        Returns:
            The joined text, the words and the tokens, with times on the utterance's clock.
        """
        self.windows = []
        if not len(audio):
            return "", [], []
        audio = _drop_trailing_silence(audio, start_ts, self._sample_rate, silences)
        if len(audio) <= self._window_samples:
            result = self._generate(audio)
            self.windows.append((start_ts, start_ts + len(audio) / self._sample_rate))
            return (
                result.text,
                words_from_tokens(result.tokens, start_ts),
                tokens_from_aligned(result.tokens, start_ts),
            )

        words: list[Word] = []
        tokens: list[Token] = []
        previous_end = float("-inf")
        position = 0
        while position < len(audio):
            window_end = min(position + self._window_samples, len(audio))
            cut = self._cut(position, window_end, len(audio), start_ts, silences)
            origin = start_ts + position / self._sample_rate
            result = self._generate(audio[position:cut])
            self.windows.append((origin, start_ts + cut / self._sample_rate))
            groups = word_groups(result.tokens)
            window_words = words_from_tokens(result.tokens, origin)
            keep = [
                index
                for index, word in enumerate(window_words)
                if word.start_ts >= previous_end
            ]
            if keep:
                kept_tokens = [token for index in keep for token in groups[index]]
                words.extend(window_words[index] for index in keep)
                tokens.extend(tokens_from_aligned(kept_tokens, origin))
                previous_end = words[-1].end_ts
            logger.debug(
                "Window {:.2f}-{:.2f} s keeps {} words",
                origin,
                start_ts + cut / self._sample_rate,
                len(keep),
            )
            mx.clear_cache()
            if cut >= len(audio):
                break
            position = cut if cut < window_end else max(
                cut - self._overlap_samples, position + 1
            )
        return " ".join(word.text for word in words), words, tokens

    def _cut(
        self,
        position: int,
        window_end: int,
        audio_len: int,
        start_ts: float,
        silences: Sequence[tuple[float, float]],
    ) -> int:
        """Returns the sample where the window starting at `position` ends."""
        if window_end >= audio_len:
            return audio_len
        half_ts = start_ts + (position + self._window_samples / 2) / self._sample_rate
        end_ts = start_ts + window_end / self._sample_rate
        best_end: float | None = None
        best_length = 0.0
        for silence_start, silence_end in silences:
            if silence_end <= half_ts or silence_start >= end_ts:
                continue
            length = silence_end - silence_start
            if length > best_length:
                best_length = length
                best_end = silence_end
        if best_end is None:
            return window_end
        cut = round((best_end - start_ts) * self._sample_rate)
        return min(max(cut, position + 1), window_end)

    def _generate(self, audio: np.ndarray) -> AlignedResult:
        """Returns the model's alignment for the window audio."""
        mel = get_logmel(mx.array(audio), self._model.preprocessor_config)
        return self._model.generate(mel)[0]
