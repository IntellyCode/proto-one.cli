import numpy as np

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import SpeakerEmbedderPort
from jarvis.people.run import Run
from jarvis.people.speaker_embedder import SAMPLE_RATE


class SegmentSplitter:
    """Cuts a speech segment into runs at its sentence ends and embeds each run.

    A sentence end is a wall-clock cut time; each cut strictly inside the segment starts a new
    run. A run shorter than `short_run_s` seconds joins its previous run, or its next run when it
    is the first, so a short sentence spoken in one breath with a longer one takes that
    sentence's voice. A segment without an inner sentence end is one run. Each run is embedded
    whole.
    """

    def __init__(self, embedder: SpeakerEmbedderPort, config: PeopleConfig) -> None:
        self._embedder = embedder
        self._short_run_s = config.short_run_s

    def split(self, samples: np.ndarray, start_ts: float, sentence_ends: list[float]) -> list[Run]:
        """Returns the runs of `samples`, 16 kHz float32 audio from `start_ts`, in time order.

        Args:
            samples: The segment's audio.
            start_ts: The wall-clock time of the first sample.
            sentence_ends: The wall-clock cut times of the sentences spoken in the segment.
        """
        duration = len(samples) / SAMPLE_RATE
        cuts = sorted(end - start_ts for end in sentence_ends if 0.0 < end - start_ts < duration)
        bounds = _drop_short([0.0, *cuts, duration], self._short_run_s)
        return [
            Run(start, end, self._embedder.embed(_slice(samples, start, end)))
            for start, end in zip(bounds, bounds[1:], strict=False)
        ]


def _slice(samples: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    return samples[round(start_s * SAMPLE_RATE) : round(end_s * SAMPLE_RATE)]


def _drop_short(bounds: list[float], min_run_s: float) -> list[float]:
    """Returns `bounds` with each run under `min_run_s` joined to its previous run, or its next."""
    while len(bounds) > 2:
        short = next(
            (i for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] < min_run_s), None
        )
        if short is None:
            break
        bounds.pop(short if short > 0 else 1)
    return bounds
