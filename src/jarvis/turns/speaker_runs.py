from jarvis.contracts import FinalTranscript, Heard, HeardRun
from jarvis.memory.person_store import OWNER
from jarvis.personality.owner_name import OwnerName
from jarvis.turns.final_slice import final_since

KEPT_UTTERANCES = 1000


class SpeakerRuns:
    """The words of each voice turn as runs of the owner, who speaks every turn.

    `heard()` returns a final transcript as one run of the owner and keeps it as the utterance's
    `Heard` for `of()`; `piece()` returns the words after a time as one run, kept nowhere.
    `join()` keeps the runs of several turns, in order, under one utterance for `with_held()`,
    which the mind reads. A run carries the owner's label at the run, band `assumed`, and the
    span of its words. `owner_heard()` returns typed text as one run of the owner.
    """

    def __init__(self, owner: OwnerName):
        self._owner = owner
        self._kept: dict[str, Heard] = {}
        self._joined: dict[str, Heard] = {}

    def heard(self, final: FinalTranscript) -> Heard:
        """Returns `final` as one run of the owner and keeps it as the utterance's `Heard`."""
        heard = Heard(runs=[self._run(final.text, final.t_start, final.t_end)])
        _keep(self._kept, final.utterance_id, heard)
        return heard

    def piece(self, final: FinalTranscript, ts: float) -> Heard:
        """Returns the words of `final` that lie at or after `ts` as one run, kept nowhere."""
        words = final_since(final, ts)
        return Heard(runs=[self._run(words.text, words.t_start, words.t_end)])

    def join(self, utterance_id: str, heards: list[Heard]) -> Heard:
        """Returns the runs of `heards`, in order, kept as what the mind hears at `utterance_id`."""
        heard = Heard(runs=[run for heard in heards for run in heard.runs])
        _keep(self._joined, utterance_id, heard)
        return heard

    def with_held(self, utterance_id: str | None) -> Heard | None:
        """Returns the joined `Heard` of `utterance_id`, else its kept `Heard`, or None."""
        if utterance_id is None:
            return None
        return self._joined.get(utterance_id) or self._kept.get(utterance_id)

    def seed(self, utterance_id: str, heard: Heard):
        """Keeps `heard` as the runs of `utterance_id`."""
        _keep(self._kept, utterance_id, heard)

    def owner_heard(self, text: str, ts: float, typed: bool = False) -> Heard:
        """Returns `text` at `ts` as one run of the owner, marked `typed` when typed."""
        run = self._run(text, ts, ts).model_copy(update={"typed": typed})
        return Heard(runs=[run], typed=typed)

    def of(self, utterance_id: str | None) -> Heard | None:
        """Returns the kept `Heard` of `utterance_id`, or None."""
        return self._kept.get(utterance_id) if utterance_id is not None else None

    def _run(self, text: str, start_ts: float, end_ts: float) -> HeardRun:
        return HeardRun(
            person_id=OWNER,
            display=self._owner.label,
            band="assumed",
            text=text,
            start_ts=start_ts,
            end_ts=end_ts,
        )


def _keep(kept: dict[str, Heard], utterance_id: str, heard: Heard):
    """Keeps `heard` as the latest entry of `kept`, at most `KEPT_UTTERANCES` entries."""
    kept.pop(utterance_id, None)
    kept[utterance_id] = heard
    if len(kept) > KEPT_UTTERANCES:
        del kept[next(iter(kept))]
