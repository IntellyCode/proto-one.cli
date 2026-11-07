import threading
from collections import deque
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice

from jarvis.contracts import Lane

SAMPLE_RATE = 24_000
LANE_ORDER: tuple[Lane, ...] = ("bridge", "answer")
PROGRESS_KEPT = 1024


class AudioPlayer:
    """Two-lane playback through one 24 kHz mono float32 output stream.

    Each lane is a FIFO of clauses. The stream callback plays one clause to its end before it
    picks the next, taking the head of the bridge lane first and the head of the answer lane
    when the bridge lane is empty. A clause whose remaining audio is still being synthesised
    plays silence until more samples or its final marker arrive. Progress of the last
    `PROGRESS_KEPT` clauses is kept as the fraction of their received samples that reached the
    callback; a finished clause reads 1.0.
    """

    def __init__(
        self,
        device: str | int | None,
        blocksize: int,
        stream_factory: Callable[..., Any] = sounddevice.OutputStream,
    ):
        self._lock = threading.Lock()
        self._lanes: dict[Lane, deque[tuple[str, np.ndarray | None]]] = {
            lane: deque() for lane in LANE_ORDER
        }
        self._current: tuple[Lane, str] | None = None
        self._received: dict[str, int] = {}
        self._played: dict[str, int] = {}
        self._progress: dict[str, float] = {}
        self._stream = stream_factory(
            samplerate=SAMPLE_RATE,
            blocksize=blocksize,
            device=device,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )
        try:
            self._stream.start()
        except BaseException:
            self._stream.close()
            raise

    def enqueue(self, lane: Lane, clause_id: str, samples: np.ndarray, final: bool) -> None:
        """Appends samples of a clause to a lane.

        Args:
            lane: The lane that plays the clause.
            clause_id: The clause the samples belong to.
            samples: 24 kHz float32 mono samples, possibly empty.
            final: Whether these are the last samples of the clause.
        """
        with self._lock:
            if clause_id not in self._received:
                self._received[clause_id] = 0
                self._played[clause_id] = 0
                self._progress[clause_id] = 0.0
                if len(self._progress) > PROGRESS_KEPT:
                    del self._progress[next(iter(self._progress))]
            if len(samples):
                self._lanes[lane].append((clause_id, samples))
                self._received[clause_id] += len(samples)
            if final:
                self._lanes[lane].append((clause_id, None))

    def stop(self) -> tuple[str, float] | None:
        """Empties both lanes and returns the clause id and fraction played of the cut clause.

        Returns:
            The clause that was playing and its fraction played, or None when both lanes were
            idle.
        """
        with self._lock:
            cut = None
            if self._current is not None:
                clause_id = self._current[1]
                cut = (clause_id, self._progress[clause_id])
            for queue in self._lanes.values():
                queue.clear()
            self._current = None
            self._received.clear()
            self._played.clear()
            self._progress.clear()
            return cut

    def active(self) -> bool:
        """Returns whether a clause is playing or waiting in either lane."""
        with self._lock:
            return self._current is not None or any(self._lanes.values())

    def progress(self) -> dict[str, float]:
        """Returns the fraction played of each tracked clause, keyed by clause id."""
        with self._lock:
            return dict(self._progress)

    def close(self) -> None:
        """Closes the output stream."""
        self._stream.close()

    def _callback(self, outdata: np.ndarray, frames: int, time: Any, status: Any) -> None:
        with self._lock:
            filled = 0
            while filled < frames:
                lane = self._current[0] if self._current else self._next_lane()
                if lane is None or not self._lanes[lane]:
                    break
                queue = self._lanes[lane]
                clause_id, samples = queue[0]
                if samples is None:
                    queue.popleft()
                    self._progress[clause_id] = 1.0
                    del self._received[clause_id], self._played[clause_id]
                    self._current = None
                    continue
                self._current = (lane, clause_id)
                n = min(frames - filled, len(samples))
                outdata[filled : filled + n, 0] = samples[:n]
                filled += n
                if n == len(samples):
                    queue.popleft()
                else:
                    queue[0] = (clause_id, samples[n:])
                self._played[clause_id] += n
                self._progress[clause_id] = self._played[clause_id] / self._received[clause_id]
            outdata[filled:] = 0

    def _next_lane(self) -> Lane | None:
        return next((lane for lane in LANE_ORDER if self._lanes[lane]), None)
