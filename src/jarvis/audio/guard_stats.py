from dataclasses import dataclass


@dataclass
class GuardStats:
    """Counts of what `SpeechInput._process` drops or sees over one guarded period.

    A guarded period runs from echo listening on to off; `muted`, `playing_unguarded` and
    `user_muted` count blocks dropped by that branch, `start_edges` counts VAD start edges,
    `ignored_starts` counts start edges met with an utterance already open and no barge-in
    candidate, `candidates` counts barge-in candidates started, `abandoned` counts candidates
    dropped by the silence rule, and `max_prob` is the highest VAD probability seen.
    """

    muted: int = 0
    playing_unguarded: int = 0
    user_muted: int = 0
    start_edges: int = 0
    ignored_starts: int = 0
    candidates: int = 0
    abandoned: int = 0
    max_prob: float = 0.0

    def summary(self) -> str:
        """Returns the counters as one log line body."""
        return (
            f"muted={self.muted} "
            f"playing_unguarded={self.playing_unguarded} user_muted={self.user_muted} "
            f"start_edges={self.start_edges} ignored_starts={self.ignored_starts} "
            f"candidates={self.candidates} abandoned={self.abandoned} "
            f"max_prob={self.max_prob:.2f}"
        )
