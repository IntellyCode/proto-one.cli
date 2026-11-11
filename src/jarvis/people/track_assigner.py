import numpy as np
from scipy.optimize import linear_sum_assignment

from jarvis.contracts import TrackState

MIN_EVIDENCE_S = 1.5
OPEN_COS = 0.25
CHANGE_MARGIN = 0.10
MERGE_COS = 0.35


class TrackAssigner:
    """The anonymous voice tracks of one conversation and their assignment to people.

    A track pools the unit embeddings of its segments into a mean weighted by each segment's
    seconds. A segment joins the current track, the track of the latest segment, unless another
    track's mean matches it better by `CHANGE_MARGIN` or more, which it then joins. A segment of
    `MIN_EVIDENCE_S` seconds or more whose chosen track matches it below `OPEN_COS` opens a new
    track; a shorter segment always joins a track. `merge` joins two tracks whose means agree at
    `MERGE_COS` or more into the earlier one. `assign` matches tracks to people one to one with
    the Hungarian algorithm: the cost of a track and a person is one minus their cosine, and each
    track has its own unknown column priced at one minus `t_lo`.
    """

    def __init__(self):
        self._tracks: list[list[np.ndarray]] = []
        self._seconds: list[list[float]] = []
        self.current: int | None = None

    @property
    def means(self) -> list[np.ndarray]:
        """The normalised seconds-weighted mean of each track, in track order."""
        return [
            _unit(np.average(track, axis=0, weights=seconds))
            for track, seconds in zip(self._tracks, self._seconds, strict=True)
        ]

    def place(self, vector: np.ndarray, seconds: float) -> int:
        """Adds unit `vector` of a segment `seconds` long to its track and returns its index."""
        similarity = [float(vector @ mean) for mean in self.means]
        if not similarity:
            track = self._open()
        else:
            track = int(np.argmax(similarity))
            if similarity[track] - similarity[self.current] < CHANGE_MARGIN:
                track = self.current
            if seconds >= MIN_EVIDENCE_S and similarity[track] < OPEN_COS:
                track = self._open()
        self._tracks[track].append(vector)
        self._seconds[track].append(seconds)
        self.current = track
        return track

    def merge(self) -> tuple[int, int] | None:
        """Joins the first two tracks whose means agree at `MERGE_COS` or more.

        The later track's segments join the earlier track, the later track leaves, and the
        tracks after it move down by one index.

        Returns:
            The indices of the kept and the removed track, or None when no two tracks agree.
        """
        means = self.means
        for kept in range(len(means)):
            for removed in range(kept + 1, len(means)):
                if means[kept] @ means[removed] >= MERGE_COS:
                    self._tracks[kept] += self._tracks.pop(removed)
                    self._seconds[kept] += self._seconds.pop(removed)
                    if self.current == removed:
                        self.current = kept
                    elif self.current > removed:
                        self.current -= 1
                    return kept, removed
        return None

    def embeddings(self, track: int) -> list[np.ndarray]:
        """Returns the embeddings of `track`, oldest first."""
        return list(self._tracks[track])

    def seconds(self, track: int) -> float:
        """Returns the seconds of speech on `track`."""
        return sum(self._seconds[track])

    def assign(self, scores: list[dict[str, float]], t_lo: float) -> list[str | None]:
        """Returns the person of each track, or None for a track left unknown.

        `scores` holds, per track in track order, the cosine of its pooled mean to each person.
        """
        person_ids = list(scores[0])
        similarity = np.array([[row[p] for p in person_ids] for row in scores])
        cost = np.hstack(
            [
                1.0 - similarity.reshape(len(scores), len(person_ids)),
                np.full((len(scores), len(scores)), 1.0 - t_lo),
            ]
        )
        _, columns = linear_sum_assignment(cost)
        return [person_ids[c] if c < len(person_ids) else None for c in columns]

    def snapshot(self) -> list[TrackState]:
        """Returns each track as its pooled mean and its seconds of speech."""
        return [
            TrackState(vector=mean.tolist(), seconds=self.seconds(index))
            for index, mean in enumerate(self.means)
        ]

    def restore(self, tracks: list[TrackState], current: int | None):
        """Replaces the tracks with `tracks`, each holding its pooled mean as one embedding."""
        self._tracks = [[np.array(track.vector)] for track in tracks]
        self._seconds = [[track.seconds] for track in tracks]
        self.current = current

    def clear(self):
        """Drops every track."""
        self._tracks = []
        self._seconds = []
        self.current = None

    def _open(self) -> int:
        self._tracks.append([])
        self._seconds.append([])
        return len(self._tracks) - 1


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)
