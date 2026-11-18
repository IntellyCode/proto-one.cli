from collections.abc import Callable, Mapping

import numpy as np
from scipy.optimize import linear_sum_assignment

from jarvis.contracts import TrackState

MIN_EVIDENCE_S = 1.5
OPEN_COS = 0.25
CHANGE_MARGIN = 0.10
MERGE_COS = 0.35
MERGE_VETO = 0.20


class TrackAssigner:
    """The anonymous voice tracks of one conversation and their assignment to people.

    A track pools the unit embeddings of its segments into a mean weighted by each segment's
    seconds. `place` puts a run on the current track, the track of the latest segment, unless
    another track's mean matches it better by `CHANGE_MARGIN` or more. A run of
    `MIN_EVIDENCE_S` seconds or more whose chosen track matches it below `OPEN_COS` opens a new
    track; a shorter run whose chosen track matches it below `OPEN_COS` stays off the tracks.
    `join` adds a run the gallery recognised to a given track, opening one for a long run that
    has none. `merge` joins two tracks whose means agree at `MERGE_COS` or more when the
    gallery's scores of their means differ by less than `MERGE_VETO`; a pair the gallery
    separates stays apart and the search moves on. `assign` matches tracks to people one to one
    with the Hungarian algorithm: the cost of a track and a person is one minus their cosine
    after the person's threshold above `t_lo`, and each track has its own unknown column priced
    at one minus `t_lo`.
    """

    def __init__(self) -> None:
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

    def place(self, vector: np.ndarray, seconds: float) -> int | None:
        """Adds unit `vector` of a run `seconds` long to its track and returns its index.

        Returns None for a run under `MIN_EVIDENCE_S` whose chosen track scores below
        `OPEN_COS`; the run stays off the tracks.
        """
        similarity = [float(vector @ mean) for mean in self.means]
        if not similarity:
            track = self._open()
        else:
            track = int(np.argmax(similarity))
            if similarity[track] - similarity[self.current] < CHANGE_MARGIN:
                track = self.current
            if seconds < MIN_EVIDENCE_S and similarity[track] < OPEN_COS:
                return None
            if seconds >= MIN_EVIDENCE_S and similarity[track] < OPEN_COS:
                track = self._open()
        self._tracks[track].append(vector)
        self._seconds[track].append(seconds)
        self.current = track
        return track

    def join(self, track: int | None, vector: np.ndarray, seconds: float) -> int | None:
        """Adds a run the gallery recognised to the track of its person.

        A `track` given takes the run. A run with no track of its person opens one when it lasts
        `MIN_EVIDENCE_S` seconds or more; a shorter run stays off the tracks.

        Returns:
            The track the run joined, or None for a short run that stayed off.
        """
        if track is None:
            if seconds < MIN_EVIDENCE_S:
                return None
            track = self._open()
        self._tracks[track].append(vector)
        self._seconds[track].append(seconds)
        self.current = track
        return track

    def open(self, vector: np.ndarray, seconds: float) -> int:
        """Opens a track holding the run of unit `vector`, `seconds` long, and returns its index."""
        track = self._open()
        self._tracks[track].append(vector)
        self._seconds[track].append(seconds)
        self.current = track
        return track

    def merge(
        self, scores: Callable[[np.ndarray], dict[str, float]] = lambda _: {}
    ) -> tuple[int, int] | None:
        """Joins the first two tracks whose means agree at `MERGE_COS` or more.

        `scores` gives the cosine of a mean to each person; a pair whose scores differ by
        `MERGE_VETO` or more stays apart. The later track's segments join the earlier track, the
        later track leaves, and the tracks after it move down by one index.

        Returns:
            The indices of the kept and the removed track, or None when no pair merges.
        """
        means = self.means
        for kept in range(len(means)):
            for removed in range(kept + 1, len(means)):
                if means[kept] @ means[removed] < MERGE_COS:
                    continue
                first = scores(means[kept])
                second = scores(means[removed])
                if max((abs(first[p] - second[p]) for p in first), default=0.0) >= MERGE_VETO:
                    continue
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

    def assign(
        self,
        scores: list[dict[str, float]],
        t_lo: float,
        lows: Mapping[str, float] | None = None,
    ) -> list[str | None]:
        """Returns the person of each track, or None for a track left unknown.

        `scores` holds, per track in track order, the cosine of its pooled mean to each person.
        `lows` holds each person's assignment threshold; a score enters as its excess over the
        person's threshold above `t_lo`. Without `lows`, every person takes `t_lo`.
        """
        person_ids = list(scores[0])
        thresholds = {} if lows is None else lows
        similarity = np.array(
            [[row[p] - (thresholds.get(p, t_lo) - t_lo) for p in person_ids] for row in scores]
        )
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

    def restore(self, tracks: list[TrackState], current: int | None) -> None:
        """Replaces the tracks with `tracks`, each holding its pooled mean as one embedding."""
        self._tracks = [[np.array(track.vector)] for track in tracks]
        self._seconds = [[track.seconds] for track in tracks]
        self.current = current

    def clear(self) -> None:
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
