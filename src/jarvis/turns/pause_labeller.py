import bisect
import re

from jarvis.contracts import PauseRecord, TurnRecord
from jarvis.memory.person_store import OWNER
from jarvis.turns.pause_sample import PauseSample

BACKCHANNELS = frozenset(
    {"yeah", "yes", "yep", "mm", "mhm", "mm-hmm", "hmm", "uh-huh", "okay", "ok", "sure", "right"}
)
BACKCHANNEL_WORDS = 2
TURN_SLACK_S = 0.05


class PauseLabeller:
    """The calibration samples of logged pauses, each with its speaker and its standing label.

    The speaker of a pause is the person of its committed turn, or of the first user turn that
    ends at or after the pause's start; a turn stored without a person is the owner's. A false
    commit stands when the first user turn ending at or after the resume belongs to the pause's
    speaker, says more than a backchannel (more than `BACKCHANNEL_WORDS` words, or a word outside
    `BACKCHANNELS`), and resumes within `window_ms` of the commit. Every other false commit is
    an end sample: the commit stood for its speaker.
    """

    def __init__(self, turns: list[TurnRecord], window_ms: float):
        self._by_id = {turn.turn_id: turn for turn in turns}
        self._turns = sorted(
            (turn for turn in turns if turn.speaker == "user"), key=lambda turn: turn.t_end
        )
        self._ends = [turn.t_end for turn in self._turns]
        self._window_ms = window_ms

    def samples(self, records: list[PauseRecord]) -> list[PauseSample]:
        """Returns the labelled sample of each usable record in `records`."""
        samples = []
        for record in records:
            sample = PauseSample.from_record(record)
            if sample is None:
                continue
            turn = self._by_id.get(record.turn_id) or self._turn_after(record.started_ts)
            speaker = _person(turn)
            update: dict[str, object] = {"person_id": speaker}
            if sample.label == "false_commit" and not self._stands(record, speaker):
                update |= {"label": "end", "resume_ms": None}
            samples.append(sample.model_copy(update=update))
        return samples

    def _stands(self, record: PauseRecord, speaker: str) -> bool:
        resumed = self._turn_after(record.ended_ts)
        gap_ms = (record.ended_ts - record.ticks[-1]["ts"]) * 1000
        return (
            resumed is not None
            and _person(resumed) == speaker
            and not _backchannel(resumed.text)
            and gap_ms <= self._window_ms
        )

    def _turn_after(self, ts: float) -> TurnRecord | None:
        index = bisect.bisect_left(self._ends, ts - TURN_SLACK_S)
        return self._turns[index] if index < len(self._turns) else None


def _person(turn: TurnRecord | None) -> str:
    """Returns the person of `turn`, the owner for a turn without one."""
    return OWNER if turn is None or turn.person_id is None else turn.person_id


def _backchannel(text: str) -> bool:
    """Returns whether `text` is a backchannel."""
    words = re.findall(r"[a-z'-]+", text.lower())
    return 0 < len(words) <= BACKCHANNEL_WORDS and all(word in BACKCHANNELS for word in words)
