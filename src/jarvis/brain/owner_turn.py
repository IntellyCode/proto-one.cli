from typing import TYPE_CHECKING

from jarvis.brain.confirmation import Confirmation
from jarvis.contracts import Heard, HeardRun, TurnRecord
from jarvis.memory.person_store import OWNER
from jarvis.memory.turn_log import TurnLog

if TYPE_CHECKING:
    from jarvis.turns.speaker_runs import SpeakerRuns

SENTENCE_MARKS = (".", "?", "!")
RECENT_TURNS = 20
UNANSWERED = "the owner has yet to answer the read-back"


class OwnerTurn:
    """Tells whether a turn is the owner's own.

    A turn is the owner's own when it is typed, or when the owner's voice with identity band
    `known` speaks it; a `tentative` band labels the speaker. A voice turn is judged by its runs
    of at least `SpeakerRuns.short_run_s` seconds of labelled speech, the speakers of its
    request, and by all its runs when none is that long; the runs of a voice turn are every run
    of the words it covers (`SpeakerRuns.covered`), else the runs of its utterance that overlap
    its span; every judged run is the owner's at band `known`. A run that ends in a sentence
    mark (`.`, `?` or `!`), whatever its length, is the owner's at band `known` or `tentative`;
    a sentence no label holds is a run of band `unknown`.
    `refusal` names what keeps a turn from the owner, and `run_refusal` what keeps the speakers
    of a speech from him. `answer_refusal` names what keeps a turn from being an answer in the
    owner's voice: a typed turn is one, and a voice turn is one when every run is the owner's at
    band `known` or `tentative`. `present` tells whether a conversation is
    open and its latest user turn, ended within a time limit, is the owner's own. `confirmation`
    judges the latest user turn since a read-back as the owner's yes in the `strict` or `general`
    mode of `automation.confirm`. Each judgment first awaits the turns still being written with
    their settled speakers (`SpeakerRuns.written`, at most 1.5 s).
    """

    def __init__(self, turns: TurnLog, speakers: "SpeakerRuns | None"):
        self._turns = turns
        self._speakers = speakers

    async def present(self, conversation_id: str | None, within_s: float, now: float) -> bool:
        """Returns whether `conversation_id` is open and its latest user turn is the owner's own.

        The turn ended within `within_s` seconds of `now`.
        """
        await self._written()
        turn = await self._turns.last_user_turn()
        return (
            conversation_id is not None
            and turn is not None
            and turn.conversation_id == conversation_id
            and now - turn.t_end <= within_s
            and await self.holds(turn.turn_id)
        )

    async def confirmation(self, read_ts: float, mode: str, window_s: float) -> Confirmation:
        """Returns the owner's answer to the read-back that began at `read_ts`.

        The latest voice or text turn since `read_ts` answers. In `strict` mode it confirms when
        it is the owner's own (`refusal`). In `general` mode it also confirms in the owner's
        voice at band `tentative` or `known` (`answer_refusal`) when the latest user turn that
        started before `read_ts` is the owner's own and ended within `window_s` seconds of it.
        """
        await self._written()
        turns = [
            *await self._turns.since(read_ts, "voice"),
            *await self._turns.since(read_ts, "text"),
        ]
        if not turns:
            return Confirmation(turn_id=None, refusal=UNANSWERED)
        latest = max(turns, key=lambda turn: turn.t_start)
        reason = await self.refusal(latest.turn_id)
        if (
            reason is not None
            and mode == "general"
            and await self._owner_before(read_ts, window_s)
            and await self.answer_refusal(latest.turn_id) is None
        ):
            reason = None
        return Confirmation(turn_id=latest.turn_id, refusal=reason)

    async def holds(self, turn_id: str | None) -> bool:
        """Returns whether `turn_id` is the owner's own turn."""
        return await self.refusal(turn_id) is None

    async def refusal(self, turn_id: str | None) -> str | None:
        """Returns what keeps `turn_id` from being the owner's own turn, or None when it is his."""
        if turn_id is None:
            return "the request carries no turn"
        await self._written()
        turn = await self._turns.get(turn_id)
        if turn is None:
            return f"turn {turn_id} is missing from the turn log"
        if turn.channel == "text":
            return None
        return self.run_refusal(self._runs_of(turn), turn_id)

    async def answer_refusal(self, turn_id: str) -> str | None:
        """Returns what keeps `turn_id` from being an answer in the owner's voice, or None."""
        await self._written()
        turn = await self._turns.get(turn_id)
        if turn is None:
            return f"turn {turn_id} is missing from the turn log"
        if turn.channel == "text":
            return None
        heard = self._runs_of(turn)
        if heard is None or not heard.runs:
            return f"the speakers of turn {turn_id} are unknown"
        other = next((run for run in heard.runs if not _owner_voice(run)), None)
        if other is None:
            return None
        return (
            f'{other.display} (band {other.band}, {other.speech_s:.2f} s) said "{other.text}" '
            f"in turn {turn_id}"
        )

    def _runs_of(self, turn: TurnRecord) -> Heard | None:
        """Returns the runs of the words `turn` covers, else of its utterance within its span."""
        if self._speakers is None:
            return None
        covered = self._speakers.covered(turn.turn_id)
        if covered is not None:
            return covered
        return _within(self._speakers.of(turn.utterance_id), turn)

    async def _written(self):
        if self._speakers is not None:
            await self._speakers.written()

    async def _owner_before(self, read_ts: float, window_s: float) -> bool:
        turns = await self._turns.recent(RECENT_TURNS, read_ts)
        users = [turn for turn in turns if turn.speaker == "user"]
        return (
            bool(users)
            and read_ts - users[-1].t_end <= window_s
            and await self.holds(users[-1].turn_id)
        )

    def run_refusal(self, heard: Heard | None, turn_id: str) -> str | None:
        """Returns what keeps the speakers `heard` of turn `turn_id` from the owner, or None."""
        if heard is None or not heard.runs:
            return f"the speakers of turn {turn_id} are unknown"
        long_s = self._speakers.short_run_s
        judged = [run for run in heard.runs if run.speech_s >= long_s] or heard.runs
        other = next((run for run in judged if not _owner_known(run)), None) or next(
            (run for run in heard.runs if _complete(run) and not _owner_voice(run)), None
        )
        if other is None:
            return None
        return (
            f'{other.display} (band {other.band}, {other.speech_s:.2f} s) said "{other.text}" '
            f"in turn {turn_id}"
        )


def _within(heard: Heard | None, turn: TurnRecord) -> Heard | None:
    """Returns the runs of `heard` that overlap the span of `turn`, or `heard` when none does."""
    if heard is None:
        return None
    runs = [run for run in heard.runs if run.end_ts > turn.t_start and run.start_ts < turn.t_end]
    return Heard(runs=runs, typed=heard.typed) if runs else heard


def _complete(run: HeardRun) -> bool:
    return run.text.rstrip().endswith(SENTENCE_MARKS)


def _owner_known(run: HeardRun) -> bool:
    return run.person_id == OWNER and run.band == "known"


def _owner_voice(run: HeardRun) -> bool:
    return run.person_id == OWNER and run.band in ("known", "tentative")
