from typing import TYPE_CHECKING

from jarvis.contracts import Heard, HeardRun
from jarvis.memory.person_store import OWNER
from jarvis.memory.turn_log import TurnLog

if TYPE_CHECKING:
    from jarvis.turns.speaker_runs import SpeakerRuns


class OwnerTurn:
    """Tells whether a turn is the owner's own.

    A turn is the owner's own when it is typed, or when the owner's voice with identity band
    `known` speaks it; a `tentative` band labels the speaker. A voice turn is judged by its runs
    of at least `SpeakerRuns.short_run_s` seconds of labelled speech, the speakers of its
    request, and by all its runs when none is that long; every judged run is the owner's at
    band `known`.
    `refusal` names what keeps a turn from the owner, and `run_refusal` what keeps the speakers
    of a speech from him. `answer_refusal` names what keeps a turn from being an answer in the
    owner's voice: a typed turn is one, and a voice turn is one when every run is the owner's at
    band `known` or `tentative`. `present` tells whether a conversation is
    open and its latest user turn, ended within a time limit, is the owner's own.
    """

    def __init__(self, turns: TurnLog, speakers: "SpeakerRuns | None"):
        self._turns = turns
        self._speakers = speakers

    async def present(self, conversation_id: str | None, within_s: float, now: float) -> bool:
        """Returns whether `conversation_id` is open and its latest user turn is the owner's own.

        The turn ended within `within_s` seconds of `now`.
        """
        turn = await self._turns.last_user_turn()
        return (
            conversation_id is not None
            and turn is not None
            and turn.conversation_id == conversation_id
            and now - turn.t_end <= within_s
            and await self.holds(turn.turn_id)
        )

    async def holds(self, turn_id: str | None) -> bool:
        """Returns whether `turn_id` is the owner's own turn."""
        return await self.refusal(turn_id) is None

    async def refusal(self, turn_id: str | None) -> str | None:
        """Returns what keeps `turn_id` from being the owner's own turn, or None when it is his."""
        if turn_id is None:
            return "the request carries no turn"
        turn = await self._turns.get(turn_id)
        if turn is None:
            return f"turn {turn_id} is missing from the turn log"
        if turn.channel == "text":
            return None
        heard = self._speakers.of(turn.utterance_id) if self._speakers else None
        return self.run_refusal(heard, turn_id)

    async def answer_refusal(self, turn_id: str) -> str | None:
        """Returns what keeps `turn_id` from being an answer in the owner's voice, or None."""
        turn = await self._turns.get(turn_id)
        if turn is None:
            return f"turn {turn_id} is missing from the turn log"
        if turn.channel == "text":
            return None
        heard = self._speakers.of(turn.utterance_id) if self._speakers else None
        if heard is None or not heard.runs:
            return f"the speakers of turn {turn_id} are unknown"
        other = next((run for run in heard.runs if not _owner_voice(run)), None)
        if other is None:
            return None
        return (
            f'{other.display} (band {other.band}, {other.speech_s:.2f} s) said "{other.text}" '
            f"in turn {turn_id}"
        )

    def run_refusal(self, heard: Heard | None, turn_id: str) -> str | None:
        """Returns what keeps the speakers `heard` of turn `turn_id` from the owner, or None."""
        if heard is None or not heard.runs:
            return f"the speakers of turn {turn_id} are unknown"
        long_s = self._speakers.short_run_s
        judged = [run for run in heard.runs if run.speech_s >= long_s] or heard.runs
        other = next((run for run in judged if not _owner_known(run)), None)
        if other is None:
            return None
        return (
            f'{other.display} (band {other.band}, {other.speech_s:.2f} s) said "{other.text}" '
            f"in turn {turn_id}"
        )


def _owner_known(run: HeardRun) -> bool:
    return run.person_id == OWNER and run.band == "known"


def _owner_voice(run: HeardRun) -> bool:
    return run.person_id == OWNER and run.band in ("known", "tentative")
