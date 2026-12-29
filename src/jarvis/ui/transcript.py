import json
import re
from dataclasses import replace
from datetime import datetime

from rich.text import Text

from jarvis.agents import Agents
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentFinished,
    ClauseStarted,
    Correction,
    Event,
    ListeningChanged,
    PartialTranscript,
    PlaybackChanged,
    ToolAnswered,
    ToolCalled,
    TranscriptionChanged,
    TurnProvisional,
    TurnReceived,
    TurnRecord,
    TurnRecorded,
    TurnWithdrawn,
    UserTextSubmitted,
)
from jarvis.speech.joined_text import joined_text
from jarvis.ui.entry import Entry
from jarvis.ui.latex_text import MarkdownWords
from jarvis.ui.live_words import LiveWords
from jarvis.ui.tool_frame import RUNNING
from jarvis.ui.transcript_printer import TranscriptPrinter

OWNER = "You"
JARVIS = "Jarvis"
JOIN_GAP_S = 5.0
PROVISIONAL = ("provisional", "received")


class Transcript:
    """The conversation as entries, filled from bus events.

    An event with an id updates the entry of that id, and a turn's record replaces its words,
    spoken and typed alike. His turn goes by utterance id: its words show in `live` while he
    speaks, then as a provisional entry, then as the record. Words he drops leave; words he goes on
    from stay, and `live` then holds those after them. Jarvis's reply goes by reply id: one turn
    that shows its words as they are spoken, and a block for each tool call, under the reply's
    entries. A reply that opens with a tool call carries its label on that block, and its words
    follow without one. A voice turn that starts within `JOIN_GAP_S` of the end of the latest
    entry, a turn of the same speaker, joins it.
    """

    def __init__(
        self,
        chars_per_s: float = 1.0,
        show_partials: bool = True,
        agents: Agents | None = None,
    ) -> None:
        """Holds an empty conversation.

        Args:
            chars_per_s: The speaking rate, which times a clause of unknown length.
            show_partials: Whether `live` holds his words while he speaks.
            agents: The agents whose start blocks show their core and outcome.
        """
        self.entries: list[Entry] = []
        self.live: dict[str, LiveWords] = {}
        self._chars_per_s = chars_per_s
        self._show_partials = show_partials
        self._agents = agents
        self._printer = TranscriptPrinter()
        self._numbers = 0
        self._spoken: dict[str, list[str]] = {}
        self._speaking: dict[str, list[tuple[str, float, float | None]]] = {}
        self._closed: set[str] = set()
        self._heard_until: dict[str, float] = {}
        self._shown_until: dict[str, float] = {}
        self._transcribing = False
        self._dictated: set[str] = set()
        self._calls: dict[str, tuple[str, str]] = {}
        self._starts: dict[str, str] = {}
        self._outcomes: dict[str, str] = {}

    def apply(self, event: Event, now: float) -> Entry | None:
        """Updates the entries with `event`, which arrived at `now`.

        Returns:
            For a `TurnRecorded` with words, that turn alone under its speaker's label.
        """
        match event:
            case (
                PartialTranscript(utterance_id=utterance_id)
                | TurnProvisional(utterance_id=utterance_id)
            ) if self._transcribing or utterance_id in self._dictated:
                self._dictated.add(utterance_id)
            case PartialTranscript():
                self._partial(event)
            case TurnProvisional():
                self._provisional(event)
            case TurnReceived(utterance_id=utterance_id):
                index = self._find(utterance_id, PROVISIONAL)
                if index is not None:
                    self.entries[index] = replace(self.entries[index], state="received")
            case TurnWithdrawn():
                self._withdrawn(event)
            case UserTextSubmitted(text=text, utterance_id=utterance_id):
                self.add_turn(OWNER, text, key=utterance_id)
            case TurnRecorded(record=record):
                return self._recorded(record)
            case ClauseStarted():
                self._clause(event, now)
            case PlaybackChanged(playing=False):
                self.reveal(now)
                for reply, clauses in self._speaking.items():
                    words = self._printer.revealed(clauses, now, self._chars_per_s)
                    self._spoken[reply].append(words)
                    clauses.clear()
            case ToolCalled():
                self._tool_called(event)
            case ToolAnswered():
                self._tool_answered(event)
            case AgentChanged() | AgentFinished() | AgentAsked():
                self._note_outcome(event)
            case TranscriptionChanged(on=on):
                self._transcribing = on
                self.live.clear()
                self._heard_until.clear()
                self._shown_until.clear()
                self.entries = [e for e in self.entries if e.state not in PROVISIONAL]
            case ListeningChanged(muted=True):
                self.live.clear()
        return None

    def reveal(self, now: float) -> bool:
        """Shows the words of Jarvis's replies spoken by `now`; returns whether an entry changed."""
        changed = False
        for reply, clauses in self._speaking.items():
            current = self._printer.revealed(clauses, now, self._chars_per_s)
            words = joined_text([text for text in (*self._spoken[reply], current) if text])
            index = self._find(reply, ("live",))
            if index is not None and words and self.entries[index].words != words:
                self.entries[index] = replace(self.entries[index], words=words)
                changed = True
        return changed

    def history(self, records: list[TurnRecord]) -> None:
        """Appends the earlier turns of the conversation, oldest first."""
        for record in records:
            entry = self._turn(record)
            if record.channel == "voice":
                self._append(entry, record.t_start)
            else:
                self.entries.append(entry)

    def add_turn(
        self,
        label: str,
        words: str | Text | MarkdownWords,
        span: tuple[float, float] | None = None,
        key: str = "",
        stamp: str | None = None,
    ) -> None:
        """Appends a turn of the speaker `label`.

        Args:
            label: The speaker.
            words: The words, which may carry their own styles or be markdown.
            span: The start and end seconds of a voice turn, which may then join the latest.
            key: The utterance id a later record replaces the words by.
            stamp: The time of the turn, the current `HH:MM` when None.
        """
        stamp = _clock() if stamp is None else stamp
        t_end = None if span is None else span[1]
        entry = Entry("turn", key=key, label=label, words=words, stamp=stamp, t_end=t_end)
        self._append(entry, None if span is None else span[0])

    def add_tool(
        self, name: str, args: str, result: str, label: str = "", stamp: str | None = None
    ) -> int:
        """Appends the block of the tool call `name` and returns its key.

        Args:
            name: The header of the block.
            args: The arguments of the call.
            result: The result of the call so far.
            label: The speaker of a block that opens a turn.
            stamp: The time of a labelled block, the current `HH:MM` when None.
        """
        self._numbers += 1
        stamp = (_clock() if stamp is None else stamp) if label else ""
        block = Entry(
            "tool",
            key=self._numbers,
            label=label,
            stamp=stamp,
            name=name,
            args=args,
            result=result,
        )
        self.entries.append(block)
        return self._numbers

    def set_tool_result(self, key: str | int, result: str, name: str | None = None) -> None:
        """Replaces the result of the block `key`, and its header when `name` is given."""
        for index, entry in enumerate(self.entries):
            if entry.kind == "tool" and entry.key == key:
                header = entry.name if name is None else name
                self.entries[index] = replace(entry, result=result, name=header)

    def note(self, words: str | Text, dim: bool = False) -> None:
        """Appends a line of the system."""
        self.entries.append(Entry("line", words=words, dim=dim))

    def clear(self) -> None:
        """Removes every entry."""
        self.entries.clear()

    def _find(self, key: str, states: tuple[str, ...]) -> int | None:
        for index, entry in enumerate(self.entries):
            if entry.kind == "turn" and entry.key == key and entry.state in states:
                return index
        return None

    def _append(self, entry: Entry, t_start: float | None) -> None:
        last = self.entries[-1] if self.entries else None
        if (
            t_start is None
            or last is None
            or last.kind != "turn"
            or last.state != "final"
            or last.label != entry.label
            or last.t_end is None
            or t_start - last.t_end >= JOIN_GAP_S
        ):
            self.entries.append(entry)
            return
        offset = len(last.words) + 1
        moved = [
            c.model_copy(update={"start": c.start + offset, "end": c.end + offset})
            for c in entry.corrections
        ]
        self.entries[-1] = replace(
            last,
            key=entry.key,
            words=f"{last.words} {entry.words}",
            corrections=(*last.corrections, *moved),
            t_end=entry.t_end,
        )

    def _turn(self, record: TurnRecord) -> Entry:
        voice = record.channel == "voice"
        corrections: list[Correction] = record.corrections if voice else []
        return Entry(
            "turn",
            key=record.utterance_id or "",
            reply=record.utterance_id or "" if record.speaker == "assistant" else "",
            label=OWNER if record.speaker == "user" else JARVIS,
            words=record.text,
            corrections=tuple(corrections),
            stamp=_clock(),
            t_end=record.t_end if voice else None,
        )

    def _recorded(self, record: TurnRecord) -> Entry | None:
        turn = self._turn(record)
        t_start = record.t_start if record.channel == "voice" else None
        if record.speaker == "assistant":
            self._record_reply(turn, t_start)
        else:
            self._record_owner(turn, t_start, record.t_end)
        return turn if record.text else None

    def _record_reply(self, turn: Entry, t_start: float | None) -> None:
        self._spoken.pop(turn.reply, None)
        self._speaking.pop(turn.reply, None)
        own = [i for i, e in enumerate(self.entries) if turn.reply and e.reply == turn.reply]
        live = None if not turn.reply else self._find(turn.reply, ("live",))
        opens = not own
        if live is not None:
            opens = bool(self.entries.pop(live).label)
        if not turn.words:
            return
        if not opens:
            at = own[-1] + 1 if live is None else live
            self.entries.insert(at, replace(turn, label="", stamp="", t_end=None))
        elif live is not None and live < len(self.entries):
            self.entries.insert(live, turn)
        else:
            self._append(turn, t_start)

    def _record_owner(self, turn: Entry, t_start: float | None, t_end: float) -> None:
        index = None if not turn.key else self._find(turn.key, (*PROVISIONAL, "final"))
        if t_start is None:
            if index is None:
                self.entries.append(turn)
            else:
                self.entries[index] = replace(self.entries[index], words=turn.words)
            return
        self._closed.add(turn.key)
        self._heard_until.pop(turn.key, None)
        self._shown_until.pop(turn.key, None)
        for key, words in list(self.live.items()):
            if words.start_ts is None or words.start_ts < t_end:
                del self.live[key]
                self._closed.add(key)
        if index is None:
            self._append(turn, t_start)
            return
        above = [e for e in self.entries[:index] if e.state not in PROVISIONAL]
        below = self.entries[index + 1 :]
        self.entries = above
        if below:
            self.entries += [turn, *below]
        else:
            self._append(turn, t_start)

    def _partial(self, event: PartialTranscript) -> None:
        utterance_id = event.utterance_id
        if (
            not self._show_partials
            or utterance_id in self._closed
            or utterance_id in self._heard_until
        ):
            return
        words = LiveWords.since(event, self._shown_until.get(utterance_id))
        if words is None:
            self.live.pop(utterance_id, None)
        else:
            self.live[utterance_id] = words

    def _provisional(self, event: TurnProvisional) -> None:
        self._heard_until[event.utterance_id] = event.end_ts
        self._shown_until.pop(event.utterance_id, None)
        self.live.pop(event.utterance_id, None)
        entry = Entry(
            "turn", key=event.utterance_id, label=OWNER, words=event.text, state="provisional"
        )
        index = self._find(event.utterance_id, PROVISIONAL)
        if index is None:
            self.entries.append(entry)
        else:
            self.entries[index] = entry

    def _withdrawn(self, event: TurnWithdrawn) -> None:
        end_ts = self._heard_until.pop(event.utterance_id, None)
        if event.dropped:
            self.live.pop(event.utterance_id, None)
            index = self._find(event.utterance_id, PROVISIONAL)
            if index is not None:
                del self.entries[index]
        elif end_ts is not None:
            self._shown_until[event.utterance_id] = end_ts

    def _reply_end(self, reply: str) -> tuple[int, bool]:
        """Returns where the next entry of `reply` goes and whether it opens the reply."""
        own = [i for i, entry in enumerate(self.entries) if entry.reply == reply]
        return (own[-1] + 1, False) if own else (len(self.entries), True)

    def _clause(self, event: ClauseStarted, now: float) -> None:
        reply = event.utterance_id
        clauses = self._speaking.setdefault(reply, [])
        self._spoken.setdefault(reply, [])
        clauses[:] = [
            (text, started, now - started if seconds is None else seconds)
            for text, started, seconds in clauses
        ]
        clauses.append((event.text, now, event.seconds))
        if self._find(reply, ("live",)) is None:
            at, opens = self._reply_end(reply)
            label = JARVIS if opens else ""
            entry = Entry("turn", key=reply, reply=reply, label=label, state="live", stamp=_clock())
            self.entries.insert(at, entry)

    def _tool_called(self, event: ToolCalled) -> None:
        _, core = self._agent_of(event.name, event.args, "")
        name = event.name if core is None else f"{event.name} · Core {core}"
        at, opens = self._reply_end(event.reply_id)
        self._calls[event.call_id] = (event.name, event.args)
        block = Entry(
            "tool",
            key=event.call_id,
            reply=event.reply_id,
            label=JARVIS if opens else "",
            stamp=_clock() if opens else "",
            name=name,
            args=event.args,
            result=RUNNING,
        )
        self.entries.insert(at, block)

    def _tool_answered(self, event: ToolAnswered) -> None:
        """Completes the block of a tool call; an agent start keeps its agent's outcome."""
        if event.call_id not in self._calls:
            return
        name, args = self._calls.pop(event.call_id)
        shown = event.result
        if event.failed and not shown.lower().startswith("error"):
            shown = f"Error: {shown}"
        agent_id, core = self._agent_of(name, args, shown)
        header = name if core is None else f"{name} · Core {core}"
        if name == "agent_start" and agent_id:
            self._starts[agent_id] = event.call_id
            shown = self._outcomes.get(agent_id, shown)
        self.set_tool_result(event.call_id, shown, name=header)

    def _agent_of(self, name: str, args: str, result: str) -> tuple[str | None, int | None]:
        if not name.startswith("agent_") or self._agents is None:
            return None, None
        if name == "agent_start":
            started = re.match(r"Core (\d+) \(id (\w+)\)", result)
            return (started.group(2), int(started.group(1))) if started else (None, None)
        try:
            ref = str(json.loads(args)["agent"])
        except (ValueError, KeyError, TypeError):
            return None, None
        try:
            record = self._agents.record(self._agents.resolve(ref))
            return record.agent_id, record.core
        except ValueError:
            named = re.fullmatch(r"(?:core\s*)?(\d+)", ref.strip(), re.IGNORECASE)
            return None, int(named.group(1)) if named else None

    def _note_outcome(self, event: AgentChanged | AgentFinished | AgentAsked) -> None:
        """Shows the outcome of an agent in its start block, now or when the block appears."""
        if self._agents is None:
            return
        try:
            label = self._agents.record(event.agent_id).label
        except ValueError:
            return
        match event:
            case AgentChanged(status="starting"):
                outcome = f"{label} runs"
            case AgentChanged(status="stopped" | "failed" as status):
                outcome = f"{label} {status}"
            case AgentFinished():
                outcome = f"{label} finished"
            case AgentAsked():
                outcome = f"{label} asks"
            case _:
                return
        self._outcomes[event.agent_id] = outcome
        if event.agent_id in self._starts:
            self.set_tool_result(self._starts[event.agent_id], outcome)


def _clock() -> str:
    return datetime.now().strftime("%H:%M")
