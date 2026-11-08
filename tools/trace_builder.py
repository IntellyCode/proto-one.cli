from pathlib import Path

from tools.dialogue import Dialogue
from tools.dialogue_report import DialogueReport
from tools.log_event import LogEvent
from tools.send_mark import SendMark
from tools.stage_timings import StageTimings
from tools.state_transition import StateTransition
from tools.stored_turn import StoredTurn
from tools.transcript_line import TranscriptLine
from tools.turn_trace import TurnTrace

SPEECH = "Jarvis: "


class TraceBuilder:
    """Merges the app log, the turn database and the terminal transcript into one report.

    Each scripted turn pairs with the user turn written at its send and the next assistant turn.
    The bridge line comes from the floor event of the log, the first answer from the first spoken
    transcript line after the bridge, and the end of the answer from the assistant turn.
    """

    def build(
        self,
        dialogue: Dialogue,
        sends: list[SendMark],
        lines: list[TranscriptLine],
        events: list[LogEvent],
        stored: list[StoredTurn],
        data_dir: Path,
        started_ts: float,
        finished_ts: float,
        model_roles: dict[str, int],
    ) -> DialogueReport:
        """Returns the report of one run of `dialogue`."""
        users = [turn for turn in stored if turn.speaker == "user"]
        assistants = [turn for turn in stored if turn.speaker == "assistant"]
        turns = []
        for index, mark in enumerate(sends):
            user = users[index] if index < len(users) else None
            assistant = _assistant(assistants, users, user, index)
            window = sends[index + 1].ts if index + 1 < len(sends) else finished_ts
            turns.append(
                self._trace(
                    index,
                    dialogue.turns[index],
                    mark,
                    window,
                    user,
                    assistant,
                    lines,
                    events,
                )
            )
        return DialogueReport(
            data_dir=str(data_dir),
            started_ts=started_ts,
            finished_ts=finished_ts,
            model_calls=sum(model_roles.values()),
            model_roles=model_roles,
            turns=turns,
        )

    def _trace(
        self,
        index: int,
        say: str,
        mark: SendMark,
        window: float,
        user: StoredTurn | None,
        assistant: StoredTurn | None,
        lines: list[TranscriptLine],
        events: list[LogEvent],
    ) -> TurnTrace:
        commit_ts = user.created_ts if user is not None else None
        floor = _floor(events, commit_ts)
        bridge_text = floor.value if floor is not None else None
        if bridge_text is None and assistant is not None:
            bridge_text = assistant.bridge_text
        bridge_source = assistant.bridge_source if assistant is not None else None
        speech = [
            line
            for line in lines
            if mark.mono <= line.t and line.ts < window and SPEECH in line.text
        ]
        answer, social = _first_answer(speech, bridge_text)
        first_ts = answer.ts if answer is not None else None
        if assistant is not None:
            answer_end_ts = assistant.t_end
        else:
            answer_end_ts = speech[-1].ts if speech else None
        floor_s = floor.elapsed_s if floor is not None else None
        floor_base = commit_ts + floor_s if commit_ts is not None and floor_s is not None else None
        first_base = floor_base if floor_base is not None else commit_ts
        timings = StageTimings.measure(
            submit_ms=_delta_ms(commit_ts, mark.ts),
            floor_ms=None if floor_s is None else floor_s * 1000,
            first_ms=_delta_ms(first_ts, first_base),
            stream_ms=_nonnegative(answer_end_ts, first_ts),
        )
        transitions = [
            StateTransition(ts=event.ts, previous=event.previous, state=event.value)
            for event in events
            if event.kind == "transition"
            and event.value is not None
            and mark.ts <= event.ts < window
        ]
        return TurnTrace(
            index=index,
            say=say,
            commit_ts=commit_ts,
            bridge_text=bridge_text,
            bridge_source=bridge_source,
            first_answer_text=_answer_text(answer, social, bridge_text, assistant),
            answer_end_ts=answer_end_ts,
            social=social,
            timings=timings,
            state_transitions=transitions,
        )


def _assistant(
    assistants: list[StoredTurn],
    users: list[StoredTurn],
    user: StoredTurn | None,
    index: int,
) -> StoredTurn | None:
    if user is None:
        return None
    ceiling = users[index + 1].created_ts if index + 1 < len(users) else float("inf")
    for assistant in assistants:
        if user.created_ts <= assistant.created_ts < ceiling:
            return assistant
    return next(
        (assistant for assistant in assistants if assistant.created_ts >= user.created_ts),
        None,
    )


def _floor(events: list[LogEvent], commit_ts: float | None) -> LogEvent | None:
    if commit_ts is None:
        return None
    return next(
        (event for event in events if event.kind == "floor" and event.ts >= commit_ts),
        None,
    )


def _first_answer(
    speech: list[TranscriptLine], bridge_text: str | None
) -> tuple[TranscriptLine | None, bool]:
    remaining = _normalise(bridge_text) if bridge_text is not None else ""
    for line in speech:
        spoken = _normalise(_spoken(line))
        if remaining and spoken and remaining.startswith(spoken):
            remaining = remaining[len(spoken) :].strip()
            continue
        return line, False
    if bridge_text is not None and speech:
        return speech[0], True
    return None, False


def _normalise(text: str) -> str:
    return " ".join(text.split())


def _spoken(line: TranscriptLine) -> str:
    return line.text.split(SPEECH, 1)[1]


def _answer_text(
    answer: TranscriptLine | None,
    social: bool,
    bridge_text: str | None,
    assistant: StoredTurn | None,
) -> str | None:
    if social:
        return assistant.text if assistant is not None else bridge_text
    return None if answer is None else _spoken(answer)


def _delta_ms(later: float | None, earlier: float | None) -> float | None:
    if later is None or earlier is None:
        return None
    return (later - earlier) * 1000


def _nonnegative(later: float | None, earlier: float | None) -> float | None:
    delta = _delta_ms(later, earlier)
    return None if delta is None else max(0.0, delta)
