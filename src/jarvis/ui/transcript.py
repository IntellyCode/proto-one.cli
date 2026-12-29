from datetime import datetime
from itertools import takewhile

from rich.text import Text

from jarvis.agents import Agents
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentFinished,
    ClauseStarted,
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
from jarvis.ui.agent_start import AgentStart, agent_of, outcome_of
from jarvis.ui.entry import JARVIS, OWNER, Entry
from jarvis.ui.latex_text import MarkdownWords
from jarvis.ui.live_words import LiveWords
from jarvis.ui.reply import Reply
from jarvis.ui.slot import Slot
from jarvis.ui.tool_frame import RUNNING
from jarvis.ui.utterance import Utterance


class Transcript:
    """The conversation, filled from bus events.

    Its items stand in the order they began: an `Utterance` for each turn of the owner's, a
    `Reply` for each of Jarvis's, and a `Slot` for a line or a block on its own. An event finds
    its item by id. `entries` flattens the items into what a view draws, where a voice turn that
    continues the one above joins it.
    """

    EVENTS = (
        PartialTranscript,
        TurnProvisional,
        TurnReceived,
        TurnWithdrawn,
        UserTextSubmitted,
        TurnRecorded,
        ClauseStarted,
        PlaybackChanged,
        ToolCalled,
        ToolAnswered,
        AgentChanged,
        AgentFinished,
        AgentAsked,
        TranscriptionChanged,
        ListeningChanged,
    )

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
        self._chars_per_s = chars_per_s
        self._show_partials = show_partials
        self._agents = agents
        self._items: list[Slot | Reply] = []
        self._ids: dict[str | int, Slot | Reply | AgentStart | None] = {}
        self._transcribing = False
        self._numbers = 0

    @property
    def entries(self) -> list[Entry]:
        """The entries of the conversation, oldest first."""
        entries: list[Entry] = []
        for item in self._items:
            for entry in item.entries():
                if entries and entry.continues(entries[-1]):
                    entries[-1] = entry.joined(entries[-1])
                else:
                    entries.append(entry)
        return entries

    @property
    def live(self) -> dict[str, LiveWords]:
        """The words of the open utterances by utterance id."""
        if not self._show_partials:
            return {}
        return {turn.key: turn.live for turn in self._utterances() if turn.live}

    def apply(self, event: Event, now: float) -> Entry | None:
        """Updates the conversation with `event`, which arrived at `now`.

        Returns:
            For a `TurnRecorded` with words, that turn alone under its speaker's label.
        """
        match event:
            case PartialTranscript(utterance_id=key) | TurnProvisional(utterance_id=key) if (
                self._transcribing
            ):
                self._ids[key] = None
            case PartialTranscript(utterance_id=key, text=text) if text.strip() or key in self._ids:
                if turn := self._utterance(key):
                    turn.hear(event)
            case TurnProvisional(utterance_id=key):
                if turn := self._utterance(key):
                    turn.provisional(event)
            case TurnReceived(utterance_id=key):
                if (turn := self._ids.get(key)) and turn.awaits:
                    turn.set(state="received")
            case TurnWithdrawn(utterance_id=key, dropped=dropped):
                if turn := self._ids.get(key):
                    turn.withdraw(dropped)
            case UserTextSubmitted(text=text, utterance_id=key):
                if turn := self._utterance(key):
                    turn.entry = Entry("turn", key=key, label=OWNER, words=text, stamp=_clock())
            case TurnRecorded(record=record):
                return self._recorded(record)
            case ClauseStarted(utterance_id=key):
                self._reply(key).clause(event, _clock(), now)
            case PlaybackChanged(playing=False):
                for reply in self._replies():
                    reply.hush(now)
            case ToolCalled():
                self._called(event)
            case ToolAnswered():
                self._answered(event)
            case AgentChanged() | AgentFinished() | AgentAsked():
                if outcome := outcome_of(self._agents, event):
                    start = self._start(event.agent_id)
                    start.outcome = outcome
                    start.show()
            case TranscriptionChanged(on=on):
                self._transcribe(on)
            case ListeningChanged(muted=True):
                for turn in self._utterances():
                    turn.live = None
        return None

    def reveal(self, now: float) -> bool:
        """Shows the words of Jarvis's replies spoken by `now`; returns whether any changed."""
        return any([reply.reveal(now) for reply in self._replies()])

    def history(self, records: list[TurnRecord]) -> None:
        """Appends the earlier turns of the conversation, oldest first."""
        for record in records:
            self._recorded(record)

    def add_turn(
        self,
        label: str,
        words: str | Text | MarkdownWords,
        span: tuple[float, float] | None = None,
        stamp: str | None = None,
    ) -> None:
        """Appends a turn of the speaker `label`.

        Args:
            label: The speaker.
            words: The words, which may carry their own styles or be markdown.
            span: The start and end seconds of a voice turn, which may then join the latest.
            stamp: The time of the turn, the current `HH:MM` when None.
        """
        t_start, t_end = (None, None) if span is None else span
        stamp = _clock() if stamp is None else stamp
        turn = Entry("turn", label=label, words=words, stamp=stamp, t_start=t_start, t_end=t_end)
        self._items.append(Slot(turn))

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
        self._items.append(self._block(self._numbers, name, args, result, label, stamp))
        return self._numbers

    def set_tool_result(self, key: str | int, result: str, name: str | None = None) -> None:
        """Replaces the result of the block `key`, and its header when `name` is given."""
        if block := self._ids.get(key):
            block.set(result=result, name=block.entry.name if name is None else name)

    def note(self, words: str | Text) -> None:
        """Appends a line of the system."""
        self._items.append(Slot(Entry("line", words=words)))

    def clear(self) -> None:
        """Removes everything."""
        self._items.clear()
        self._ids.clear()

    def _utterances(self) -> list[Utterance]:
        return [item for item in self._items if isinstance(item, Utterance)]

    def _replies(self) -> list[Reply]:
        return [item for item in self._items if isinstance(item, Reply)]

    def _utterance(self, key: str) -> Utterance | None:
        """Returns the utterance `key`, a new one at the end when unknown.

        None stands for speech he dictated, which stays off the screen.
        """
        return self._ids[key] if key and key in self._ids else self._new_utterance(key)

    def _new_utterance(self, key: str) -> Utterance:
        turn = Utterance(key=key)
        self._items.append(turn)
        if key:
            self._ids[key] = turn
        return turn

    def _reply(self, key: str) -> Reply:
        """Returns the reply `key`, a new one at the end when unknown."""
        if reply := self._ids.get(key):
            return reply
        reply = Reply(key, self._chars_per_s)
        self._items.append(reply)
        if key:
            self._ids[key] = reply
        return reply

    def _start(self, agent_id: str) -> AgentStart:
        return self._ids.setdefault(agent_id, AgentStart())

    def _block(
        self, key: str | int, name: str, args: str, result: str, label: str, stamp: str | None
    ) -> Slot:
        stamp = (_clock() if stamp is None else stamp) if label else ""
        entry = Entry(
            "tool",
            key=key,
            label=label,
            stamp=stamp,
            name=name,
            args=args,
            result=result,
        )
        block = self._ids[key] = Slot(entry)
        return block

    def _called(self, event: ToolCalled) -> None:
        reply = self._reply(event.reply_id)
        label = JARVIS if reply.opens else ""
        _, header = agent_of(self._agents, event.name, event.args, "")
        reply.call(self._block(event.call_id, header, event.args, RUNNING, label, None))

    def _answered(self, event: ToolAnswered) -> None:
        """Completes the block of a tool call; an agent start keeps its agent's outcome."""
        block = self._ids.get(event.call_id)
        if block is None:
            return
        shown = event.result
        if event.failed and not shown.lower().startswith("error"):
            shown = f"Error: {shown}"
        name = block.entry.name.partition(" · ")[0]
        agent_id, header = agent_of(self._agents, name, block.entry.args, shown)
        block.set(result=shown, name=header)
        if name == "agent_start" and agent_id:
            start = self._start(agent_id)
            start.block = block
            start.show()

    def _recorded(self, record: TurnRecord) -> Entry | None:
        voice = record.channel == "voice"
        key = record.utterance_id or ""
        turn = Entry(
            "turn",
            key=key,
            label=OWNER if record.speaker == "user" else JARVIS,
            words=record.text,
            corrections=tuple(record.corrections) if voice else (),
            stamp=_clock(),
            t_start=record.t_start if voice else None,
            t_end=record.t_end if voice else None,
        )
        if record.speaker == "assistant":
            self._reply(key).record(turn)
        else:
            self._record_owner(turn, record)
        return turn if record.text else None

    def _record_owner(self, turn: Entry, record: TurnRecord) -> None:
        """Puts his record in the place of its utterance.

        A voice record also removes the words awaiting theirs above it and ends the live words
        that began before it ended.
        """
        own = self._utterance(turn.key) or self._new_utterance(turn.key)
        if record.channel == "voice":
            if own.entry is not None:
                for above in takewhile(lambda item: item is not own, self._items):
                    if isinstance(above, Utterance) and above.awaits:
                        above.entry = None
            own.close()
            for other in self._utterances():
                if other.live and (
                    other.live.start_ts is None or other.live.start_ts < record.t_end
                ):
                    other.close()
        elif own.entry is not None and turn.words:
            own.set(words=turn.words)
            return
        own.entry = turn if turn.words else None

    def _transcribe(self, on: bool) -> None:
        """Clears his unrecorded words at each change of transcription."""
        self._transcribing = on
        for turn in self._utterances():
            turn.live = turn.heard_until = turn.shown_until = None
            if turn.entry is None or turn.awaits:
                self._items.remove(turn)
                self._ids.pop(turn.key, None)


def _clock() -> str:
    return datetime.now().strftime("%H:%M")
