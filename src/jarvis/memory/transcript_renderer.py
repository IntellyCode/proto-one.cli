from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from jarvis.contracts import (
    Memory,
    Person,
    PresenceRollup,
    SignalLine,
    TurnRecord,
    WorkerTaskRecord,
)
from jarvis.memory.guest_letters import GuestLetters
from jarvis.memory.person_store import OWNER
from jarvis.signals.signal_renderer import SignalRenderer

if TYPE_CHECKING:
    from jarvis.people.owner_name import OwnerName

TYPED = "(typed at the keyboard)"


class TranscriptRenderer:
    """Renders turns, worker tasks, presence and memories as text for maintenance passes.

    Transcripts are paradigm lines written through `SignalRenderer`. A proactive turn that
    carries a task id is the delivered answer of that task. The owner's lines carry the label of
    `owner` at each render. Clock times are local `HH:MM`.
    """

    def __init__(self, owner: "OwnerName") -> None:
        self._owner = owner
        self._signals = SignalRenderer()

    def render(
        self,
        turns: list[TurnRecord],
        tasks: Sequence[WorkerTaskRecord] = (),
        with_ids: bool = True,
        persons: Sequence[Person] = (),
    ) -> str:
        """Returns one paradigm line per turn, its text opened by `[<turn_id>] ` with `with_ids`.

        A user turn of a person of `persons` reads `[Person: <name>]: <text>` for a person with a
        name and `[Guest <n>]: <text>` for a guest without one; a turn of the owner, or of no
        person, carries the owner's label. A person outside `persons`, a temporary guest or a
        forgotten person, reads `[Guest A]`, `[Guest B]` and so on, lettered in order of first
        appearance within the rendered turns. An assistant turn reads `[Said aloud]: <text>`, a
        delivered task answer `[Said aloud]: [<turn_id>] (delivered answer of task <task_id>)
        <text>`. Each task of `tasks` follows the turn that started it as `[Task]: started task
        <task_id> (effort <effort>): <question>`. A user turn addressed to a worker has its text
        opened by `(said to task <task_id>)`, a user turn typed at the keyboard by
        `(typed at the keyboard)`.
        """
        started = defaultdict(list)
        for task in tasks:
            started[task.origin_turn_id].append(task)
        by_id = {person.person_id: person for person in persons}
        letters = GuestLetters()
        lines = []
        for turn in turns:
            text = turn.text
            if turn.end_of_turn_mode == "proactive" and turn.task_id is not None:
                text = f"(delivered answer of task {turn.task_id}) {text}"
            if turn.speaker == "user" and turn.task_id is not None:
                text = f"(said to task {turn.task_id}) {text}"
            if turn.speaker == "user" and turn.channel == "text":
                text = f"{TYPED} {text}"
            if with_ids:
                text = f"[{turn.turn_id}] {text}"
            lines.append(self._line(turn, text, by_id, letters))
            lines += [
                SignalLine(
                    tag="Task",
                    label=None,
                    text=f"started task {task.task_id} (effort {task.effort}): {task.question}",
                )
                for task in started[turn.turn_id]
            ]
        return self._signals.render(lines)

    def _line(
        self, turn: TurnRecord, text: str, persons: dict[str, Person], letters: GuestLetters
    ) -> SignalLine:
        if turn.speaker == "assistant":
            return SignalLine(tag="Said aloud", label=None, text=text)
        if turn.person_id in (None, OWNER):
            return SignalLine(tag="Person", label=self._owner.label, text=text)
        if turn.person_id not in persons:
            return SignalLine(tag="Guest", label=letters.letter(turn.person_id), text=text)
        person = persons[turn.person_id]
        if person.name is None:
            return SignalLine(tag="Guest", label=str(person.guest_number), text=text)
        return SignalLine(tag="Person", label=person.name, text=text)

    def records(self, tasks: list[WorkerTaskRecord], turns: list[TurnRecord]) -> str:
        """Returns the task records block, one line per task, or `none` for no task.

        Each line reads `<task_id> | <status> | started <HH:MM> | finished <HH:MM> | delivered
        in <turn_id> | <question>`, with `-` for an unset time and for an answer delivered
        outside `turns`.
        """
        delivered = {
            turn.task_id: turn.turn_id
            for turn in turns
            if turn.end_of_turn_mode == "proactive" and turn.task_id is not None
        }
        lines = [
            f"{task.task_id} | {task.status} | started {_clock(task.started_ts)} | "
            f"finished {_clock(task.finished_ts)} | "
            f"delivered in {delivered.get(task.task_id, '-')} | {task.question}"
            for task in tasks
        ]
        return "\n".join(lines) or "none"

    def notes(self, notes: list[Memory]) -> str:
        """Returns one line per note, or `none` for no note.

        Each line reads `[<id>] about <about>, from turn <turn_id>: <statement> Quote:
        "<quote>"`.
        """
        lines = [
            f"[{note.id}] about {note.attrs['about']}, from turn {note.attrs['turn_id']}: "
            f'{note.text} Quote: "{note.attrs["quote"]}"'
            for note in notes
        ]
        return "\n".join(lines) or "none"

    def presence(self, rollups: list[PresenceRollup]) -> str:
        """Returns one line per presence rollup, or `none` for no rollup.

        Each line reads `<HH:MM> present <fraction>, activity <activity>, valence <valence>,
        arousal <arousal>`.
        """
        lines = [
            f"{_clock(rollup.window_start)} present {rollup.present_fraction}, "
            f"activity {rollup.dominant_activity}, valence {rollup.mean_valence}, "
            f"arousal {rollup.mean_arousal}"
            for rollup in rollups
        ]
        return "\n".join(lines) or "none"

    def evidence(
        self,
        turns: list[TurnRecord],
        tasks: list[WorkerTaskRecord],
        memories: list[Memory],
        rollups: list[PresenceRollup],
        persons: Sequence[Person] = (),
    ) -> str:
        """Returns the evidence of a faithfulness check over one conversation.

        It holds the transcript with task markers, written with `persons` as `render` writes it,
        the presence lines, the task records with their current status, and the memories stored
        from the conversation, one per line as `[<id>] <kind>: <text>`.
        """
        stored = "\n".join(f"[{memory.id}] {memory.kind}: {memory.text}" for memory in memories)
        return (
            f"Transcript:\n{self.render(turns, tasks, persons=persons)}\n\n"
            f"Presence during the conversation, one line per minute:\n{self.presence(rollups)}\n\n"
            f"Task records, current status:\n{self.records(tasks, turns)}\n\n"
            f"Memories stored from this conversation:\n{stored or 'none'}"
        )


def _clock(ts: float | None) -> str:
    return "-" if ts is None else f"{datetime.fromtimestamp(ts):%H:%M}"
