from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from jarvis.contracts import Memory, PresenceRollup, TurnRecord, WorkerTaskRecord


class TranscriptRenderer:
    """Renders turns, worker tasks, presence and memories as plain text for maintenance passes.

    A proactive turn that carries a task id is the delivered answer of that task. Clock times are
    local `HH:MM`.
    """

    def render(
        self,
        turns: list[TurnRecord],
        tasks: Sequence[WorkerTaskRecord] = (),
        with_ids: bool = True,
    ) -> str:
        """Returns one line per turn, `[<turn_id>] <speaker>: <text>`, or `<speaker>: <text>`.

        A delivered task answer reads `[<turn_id>] assistant (delivered answer of task <task_id>):
        <text>`. Each task of `tasks` follows the turn that started it on a line of its own,
        `    started task <task_id> (effort <effort>): <question>`.
        """
        started = defaultdict(list)
        for task in tasks:
            started[task.origin_turn_id].append(task)
        lines = []
        for turn in turns:
            speaker = turn.speaker
            if turn.end_of_turn_mode == "proactive" and turn.task_id is not None:
                speaker = f"{speaker} (delivered answer of task {turn.task_id})"
            prefix = f"[{turn.turn_id}] " if with_ids else ""
            lines.append(f"{prefix}{speaker}: {turn.text}")
            lines += [
                f"    started task {task.task_id} (effort {task.effort}): {task.question}"
                for task in started[turn.turn_id]
            ]
        return "\n".join(lines)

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
    ) -> str:
        """Returns the evidence of a faithfulness check over one conversation.

        It holds the transcript with task markers, the presence lines, the task records with
        their current status, and the memories stored from the conversation, one per line as
        `[<id>] <kind>: <text>`.
        """
        stored = "\n".join(f"[{memory.id}] {memory.kind}: {memory.text}" for memory in memories)
        return (
            f"Transcript:\n{self.render(turns, tasks)}\n\n"
            f"Presence during the conversation, one line per minute:\n{self.presence(rollups)}\n\n"
            f"Task records, current status:\n{self.records(tasks, turns)}\n\n"
            f"Memories Jarvis stored from this conversation:\n{stored or 'none'}"
        )


def _clock(ts: float | None) -> str:
    return "-" if ts is None else f"{datetime.fromtimestamp(ts):%H:%M}"
