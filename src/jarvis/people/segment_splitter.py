import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from jarvis.config.people_config import PeopleConfig
from jarvis.contracts import SpeakerEmbedderPort
from jarvis.people.run import Run
from jarvis.people.speaker_embedder import SAMPLE_RATE

FRAME_SAMPLES = 400


class SegmentSplitter:
    """Cuts a speech segment into runs of one voice and embeds each run.

    A segment of `split_min_s` seconds or more is covered by windows of `split_window_s` seconds
    every `split_hop_s` seconds. A window is voiced when at least `split_voiced_share` of its
    25 ms frames exceed `split_voiced_level` times the segment's 95th-percentile frame RMS. The
    voiced windows' embeddings group by average-linkage clustering that joins windows at a cosine
    of `split_similarity` or more, and a mode filter over `split_smooth_windows` windows smooths
    the group sequence. A change of group between two neighbouring windows puts a change point
    midway between their centres. A run shorter than `split_min_run_s` seconds joins its
    neighbour. Each run is embedded whole; a shorter segment is one run.
    """

    def __init__(self, embedder: SpeakerEmbedderPort, config: PeopleConfig) -> None:
        self._embedder = embedder
        self._config = config

    def split(self, samples: np.ndarray) -> list[Run]:
        """Returns the runs of `samples`, 16 kHz float32 audio, in time order."""
        duration = len(samples) / SAMPLE_RATE
        bounds = [0.0, duration]
        if duration >= self._config.split_min_s:
            bounds = _drop_short(
                [0.0, *self._change_points(samples), duration], self._config.split_min_run_s
            )
        return [
            Run(start, end, self._embedder.embed(_slice(samples, start, end)))
            for start, end in zip(bounds, bounds[1:], strict=False)
        ]

    def _change_points(self, samples: np.ndarray) -> list[float]:
        window = self._config.split_window_s
        last_start = len(samples) / SAMPLE_RATE - window + 1e-9
        starts = np.arange(0.0, last_start, self._config.split_hop_s)
        starts = starts[
            _voiced(
                samples,
                starts,
                window,
                self._config.split_voiced_level,
                self._config.split_voiced_share,
            )
        ]
        if len(starts) < 2:
            return []
        vectors = np.stack([self._embedder.embed(_slice(samples, s, s + window)) for s in starts])
        distance = np.clip(1.0 - vectors @ vectors.T, 0.0, 2.0)
        np.fill_diagonal(distance, 0.0)
        tree = linkage(squareform(distance, checks=False), "average")
        groups = _smooth(
            fcluster(tree, t=1.0 - self._config.split_similarity, criterion="distance"),
            self._config.split_smooth_windows,
        )
        centres = starts + window / 2
        return [
            float((centres[i - 1] + centres[i]) / 2)
            for i in range(1, len(groups))
            if groups[i] != groups[i - 1]
        ]


def _slice(samples: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    return samples[round(start_s * SAMPLE_RATE) : round(end_s * SAMPLE_RATE)]


def _voiced(
    samples: np.ndarray, starts: np.ndarray, window: float, level: float, share: float
) -> np.ndarray:
    """Returns, per window start in seconds, whether the window is voiced."""
    frames = len(samples) // FRAME_SAMPLES
    rms = np.sqrt((samples[: frames * FRAME_SAMPLES].reshape(frames, FRAME_SAMPLES) ** 2).mean(1))
    voiced = rms > level * np.percentile(rms, 95)
    per_second = SAMPLE_RATE / FRAME_SAMPLES
    return np.array(
        [
            voiced[int(s * per_second) : int((s + window) * per_second)].mean() >= share
            for s in starts
        ],
        dtype=bool,
    )


def _smooth(groups: np.ndarray, width: int) -> np.ndarray:
    """Returns `groups` with each entry set to the majority of the `width` entries around it."""
    half = width // 2
    smoothed = groups.copy()
    for i in range(len(groups)):
        around = groups[max(0, i - half) : i + half + 1]
        values, counts = np.unique(around, return_counts=True)
        if counts.max() > len(around) // 2:
            smoothed[i] = values[counts.argmax()]
    return smoothed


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
