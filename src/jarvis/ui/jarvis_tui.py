import asyncio
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TextIO

from rich.console import COLOR_SYSTEMS
from rich.text import Text
from textual.actions import SkipAction
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.events import Click, Key
from textual.widgets import ContentSwitcher, Input, Static, Tab, Tabs

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    ConversationStarted,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    PartialTranscript,
    ProposalResolved,
    SdkRunRecorded,
    StopRequested,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
)
from jarvis.ui.agents_view import AgentsView
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.die_plate import HOLDING, DiePlate
from jarvis.ui.ledger_view import LedgerView
from jarvis.ui.line_ui import LISTENING, PROMPT
from jarvis.ui.memory_view import MemoryView
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.plate_view import PlateView
from jarvis.ui.pulse_view import PulseView
from jarvis.ui.self_view import SelfView
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.transcript_printer import TranscriptPrinter
from jarvis.ui.transcript_view import TranscriptView
from jarvis.ui.ui_sources import UiSources

VIEWS = ["brain", "transcript", "agents", "memory", "self", "pulse", "ledger"]
FUNCTION_VIEWS = {
    "responder": "agents",
    "hands": "agents",
    "voice": "transcript",
    "ear": "transcript",
    "memory": "memory",
    "sleep": "memory",
    "self": "self",
    "eye": "pulse",
    "pulse": "pulse",
}
EVENTS = (
    VadFrame,
    PartialTranscript,
    TurnStateChanged,
    TurnRecorded,
    WorkerEvent,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    SdkRunRecorded,
    ProposalResolved,
    ConversationStarted,
)
LISTEN_REASONS = {
    "idle": "idle",
    "said_for_else": "for another",
    "owner": "by you",
}
STATE_WORDS = {
    "idle": "idle",
    "user_speaking": "listening",
    "user_paused": "holding",
    "user_thinking": "thinking",
    "answer_speaking": "speaking",
    "interjecting": "interjecting",
}
SPEAKING = frozenset({"answer_speaking", "interjecting"})
QUEUE_SIZE = 1024
POLL_S = 0.25
KEYS = (
    "esc map ↔ input · ←/→ views when input is empty · enter open · ctrl+t transcript · "
    "ctrl+b brain · ctrl+l ledger · ctrl+d quit"
)
MUTE_KEY = " · esc m mute"
MUTED = "MUTED · "
TROUBLE = "TROUBLE · "


class JarvisTui(App[None]):
    """The brain view: the die with its captions, six read-only views, the live and input lines.

    The top bar carries the view tabs, the turn state, the date and time and the spend of the
    day; clicking the spend opens the ledger. Clicking a block or caption opens its function's
    view. Every view sits above the shared live line, which shows the partial transcript while
    Denis speaks and the clause while Jarvis speaks, and the input line, where typing starts.
    Words the lexicon corrected draw in bold brass, in the live partial and in a voice user turn.
    A non-empty line publishes `UserTextSubmitted`, an empty line `StopRequested(source="key")`,
    and the transcript pane records the line as typed. Ctrl-D or Ctrl-C sets `quit_requested`;
    `show_closing` then turns the brain view to its closing state, with the passes that finish
    counted on the live line and the power manager, until the owner exits the app.

    Keys: Esc moves focus between the input line and the current view; ← and → change view
    while the input line is focused and empty; Ctrl-T, Ctrl-B and Ctrl-L open the transcript,
    the brain and the ledger. A printable key pressed in a view goes to the input line, and
    opening a block returns focus there.

    With `mute` set, which is voice mode, M pressed in a view toggles Denis's microphone mute
    and calls `mute` with the new state; the top bar then leads with `MUTED` and the audio ADC
    and its caption show the muted microphone. A `ListeningChanged` carries the gate's reason
    into the top bar and the live line, which read `idle`, `for another` or `by you`.
    While the voice reports a lost connection on its latest turn, read on the poll, the top bar
    leads with `TROUBLE` and the ear caption shows its trouble state. Both clear on the poll
    after the next reply starts. M pressed in the input line types, and so does M anywhere
    without `mute`. Mute is off at launch.

    One subscription of `QUEUE_SIZE` events feeds the `BrainReducer`; every event wakes the
    plate's frame timer and every event apart from `VadFrame` redraws the open view and those of
    the captions, the live line and the top bar whose content changed. A poll every `POLL_S`
    seconds reads the spend, the clause being spoken and the voice's connection trouble, and
    redraws when either or the clock changed. Frames go to `terminal`, the process's stderr
    unless the caller sets another stream on the terminal before the run.
    """

    CSS = f"""
    Screen {{ background: {BG}; color: {INK}; }}
    #top {{ height: 1; background: {BG}; }}
    #brand {{ width: 10; color: {WARM}; text-style: bold; padding: 0 1; }}
    Tabs {{ width: 1fr; height: 1; background: {BG}; }}
    Tabs Tab {{ color: {INK_DIM}; padding: 0 1; height: 1; }}
    Tabs Tab.-active {{ color: {WARM}; text-style: bold; }}
    Tabs Underline {{ display: none; }}
    #status {{ width: 58; color: {INK_DIM}; text-align: right; padding: 0 1; }}
    #rule {{ height: 1; color: {INK_FAINT}; }}
    ContentSwitcher {{ height: 1fr; }}
    #live {{ height: 1; padding: 0 2; }}
    Input {{ border: none; height: 1; padding: 0 1; background: {BG}; color: {INK}; }}
    Input:focus {{ border: none; }}
    #keys {{ height: 1; color: {INK_FAINT}; padding: 0 2; }}
    """
    BINDINGS = [
        Binding("ctrl+t", "view('transcript')", show=False, priority=True),
        Binding("ctrl+b", "view('brain')", show=False, priority=True),
        Binding("ctrl+l", "view('ledger')", show=False, priority=True),
        Binding("ctrl+d", "quit", show=False, priority=True),
        Binding("ctrl+c", "quit", show=False, priority=True),
        Binding("escape", "toggle_focus", show=False, priority=True),
        Binding("left", "step(-1)", show=False, priority=True),
        Binding("right", "step(1)", show=False, priority=True),
        Binding("m,M", "toggle_mute", show=False, priority=True),
    ]

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        sources: UiSources,
        color_system: str,
        mute: Callable[[bool], Awaitable[None]] | None = None,
    ):
        super().__init__(driver_class=TerminalDriver)
        self._mute = mute
        self.console._color_system = COLOR_SYSTEMS[color_system]
        self.terminal: TextIO = sys.__stderr__
        self.quit_requested = asyncio.Event()
        self.state = BrainState()
        self.plate = DiePlate(self.state, config.fps, id="plate")
        self.transcript = TranscriptView(id="transcript")
        self._bus = bus
        self._sources = sources
        self._reducer = BrainReducer(config.show_partials)
        self._printer = TranscriptPrinter()
        self._polled: tuple[str, str | None] | None = None
        self._shown: dict[str, tuple[str, str, tuple[tuple[int, int, str], ...]]] = {}

    def compose(self) -> ComposeResult:
        """Yields the top bar, the views, the live line, the input line and the key line."""
        with Horizontal(id="top"):
            yield Static("JARVIS", id="brand")
            yield Tabs(*[Tab(view.capitalize(), id=f"tab-{view}") for view in VIEWS])
            yield Static(self._status_text(), id="status")
        yield Static("─" * 400, id="rule")
        with ContentSwitcher(initial="brain"):
            with Horizontal(id="brain"):
                yield DieCaptions("left", self.plate, self._sources.turn)
                yield self.plate
                yield DieCaptions("right", self.plate, self._sources.turn)
            yield self.transcript
            yield AgentsView(id="agents")
            yield MemoryView(id="memory")
            yield SelfView(id="self")
            yield PulseView(id="pulse")
            yield LedgerView(id="ledger")
        yield Static("", id="live")
        yield Input(placeholder="type to Jarvis · empty Enter stops speech", id="input")
        yield Static(KEYS if self._mute is None else KEYS + MUTE_KEY, id="keys")

    def on_mount(self):
        """Focuses the input line, subscribes to the bus and starts the poll."""
        self.query_one(Tabs).can_focus = False
        self.query_one(Input).focus()
        self._subscription = self._bus.subscribe(*EVENTS, queue_size=QUEUE_SIZE)
        self.run_worker(self._follow(), name="bus")
        self.set_interval(POLL_S, self._poll)

    def on_unmount(self):
        """Closes the bus subscription."""
        self._subscription.close()

    def write(self, text: str):
        """Shows one clause of Jarvis's speech on the live line and in the transcript."""
        self.state.clause = text
        self.transcript.add(self._printer.spoken(text))
        self._redraw()

    async def action_quit(self):
        """Sets `quit_requested`; the app runs on until its owner exits it."""
        self.quit_requested.set()

    def show_closing(self):
        """Shows the brain view in its closing state and closes the input line."""
        self.state.closing = True
        self.state.closing_from = len(self.state.passes)
        self.query_one(Input).disabled = True
        self.show_view("brain")

    def show_view(self, name: str):
        """Opens the view `name`."""
        self.query_one(ContentSwitcher).current = name
        self.query_one(Tabs).active = f"tab-{name}"
        self.plate.wake()
        self._redraw()

    def action_view(self, name: str):
        """Opens the view `name`."""
        self.show_view(name)

    def action_step(self, delta: int):
        """Moves `delta` views along the tabs while the input line is focused and empty."""
        field = self.query_one(Input)
        if self.focused is not field or field.value:
            raise SkipAction()
        current = VIEWS.index(self.query_one(ContentSwitcher).current or "brain")
        self.show_view(VIEWS[(current + delta) % len(VIEWS)])

    async def action_toggle_mute(self):
        """Toggles Denis's microphone mute in voice mode, drawn first; in text mode the key types.

        The binding reaches this action from a view; the input line keeps M for typing.
        """
        if self._mute is None:
            raise SkipAction()
        self.state.user_muted = not self.state.user_muted
        self.plate.restyle()
        self._redraw()
        await self._mute(self.state.user_muted)

    def action_toggle_focus(self):
        """Moves focus between the input line and the current view."""
        field = self.query_one(Input)
        if self.focused is not field:
            field.focus()
            return
        current = self.query_one(ContentSwitcher).current
        self.query_one("#plate" if current == "brain" else f"#{current}").focus()

    def on_tabs_tab_activated(self, event: Tabs.TabActivated):
        """Opens the view of a clicked tab."""
        name = event.tab.id.removeprefix("tab-")
        if self.query_one(ContentSwitcher).current != name:
            self.show_view(name)

    def on_die_plate_opened(self, event: DiePlate.Opened):
        """Opens the view of an opened block and returns focus to the input line."""
        self.show_view(FUNCTION_VIEWS[event.function])
        self.query_one(Input).focus()

    def on_key(self, event: Key):
        """Sends a printable key pressed outside the input line to the input line."""
        field = self.query_one(Input)
        typing = event.is_printable and event.character and not field.disabled
        if typing and self.focused is not field:
            field.focus()
            field.insert_text_at_cursor(event.character)
            event.stop()

    def on_die_plate_selected(self, event: DiePlate.Selected):
        """Redraws the captions for the new selection."""
        for captions in self.query(DieCaptions):
            captions.redraw()

    def on_click(self, event: Click):
        """Opens the ledger when the spend in the top bar is clicked."""
        if event.widget is not None and event.widget.id == "status":
            self.show_view("ledger")

    def on_input_submitted(self, event: Input.Submitted):
        """Publishes a typed line, or a stop for an empty one, and records it as typed."""
        self.transcript.add(PROMPT + event.value)
        event.input.clear()
        text = event.value.strip()
        if text:
            self._bus.publish(UserTextSubmitted(ts=time.time(), text=text))
        else:
            self._bus.publish(StopRequested(ts=time.time(), source="key"))

    async def _follow(self):
        async for event in self._subscription:
            self._reducer.apply(self.state, event, time.monotonic())
            self.plate.wake()
            if isinstance(event, VadFrame):
                continue
            match event:
                case TurnRecorded(record=record) if (
                    record.speaker == "user" and record.channel == "voice"
                ):
                    self.transcript.add(self._marked(record))
                case _:
                    line = self._printer.format(event)
                    if line is not None:
                        self.transcript.add(line)
            self._redraw()

    def _poll(self):
        self.state.spent_today = self._sources.spent_today()
        self.state.connection_trouble = self._sources.connection_trouble()
        if self.state.turn_state in SPEAKING:
            self.state.clause = self._sources.clause() or self.state.clause
        polled = (self._status_text(), self.state.clause)
        if polled != self._polled:
            self._polled = polled
            self._redraw()

    def _redraw(self):
        status = Text(self._status_text())
        start = 0
        if self.state.user_muted:
            status.stylize(f"bold {WARM}", 0, len(MUTED) - 3)
            start = len(MUTED)
        if self.state.connection_trouble:
            status.stylize(f"bold {WARM}", start, start + len(TROUBLE) - 3)
        self._set("#status", status)
        self._set("#live", self._live_text())
        for captions in self.query(DieCaptions):
            captions.redraw()
        current = self.query_one(ContentSwitcher).current
        if current not in ("brain", "transcript", None):
            self.query_one(f"#{current}", PlateView).show(self.state)

    def _set(self, selector: str, text: Text):
        spans = tuple((span.start, span.end, str(span.style)) for span in text.spans)
        shown = (text.plain, str(text.style), spans)
        if self._shown.get(selector) != shown:
            self._shown[selector] = shown
            self.query_one(selector, Static).update(text, layout=False)

    def _marked(self, record: TurnRecord) -> Text:
        marked = Text("You: ", style=WARM)
        for style, piece in self._printer.segments(record.text, record.corrections):
            marked.append(piece, style=f"bold {BRASS}" if style else None)
        return marked

    def _status_text(self) -> str:
        now = datetime.now().strftime("%a %-d %b %H:%M")
        word = "closing" if self.state.closing else STATE_WORDS[self.state.turn_state]
        muted = ""
        if self.state.user_muted:
            why = LISTEN_REASONS.get(self.state.listen_reason or "", "")
            muted = f"MUTED · {why} · " if why else MUTED
        trouble = TROUBLE if self.state.connection_trouble else ""
        return f"{muted}{trouble}{word} · {now} · ${self.state.spent_today:.2f} today"

    def _live_text(self) -> Text:
        state = self.state
        if state.closing:
            done = len(state.passes) - state.closing_from
            line = f"  Saving the conversation · {done} passes done"
            return Text(line, style=f"italic {BRASS}")
        if state.user_muted:
            why = LISTEN_REASONS.get(state.listen_reason or "", "")
            line = f"  Not listening · {why}" if why else "  Not listening"
            return Text(line, style=f"italic {INK_DIM}")
        if state.clause:
            return Text("  " + self._printer.spoken(state.clause), style=f"italic {STEEL}")
        if state.partials:
            cue = LISTENING if state.turn_state in HOLDING else ""
            width = self.query_one("#live").content_size.width - len(cue)
            segments: list[tuple[str, str]] = []
            for utterance_id, text in state.partials.items():
                if segments:
                    segments.append(("", " "))
                corrections = state.partial_corrections.get(utterance_id, [])
                segments.extend(self._printer.segments(text, corrections))
            line = self._printer.partial_segments(segments, width)
            marked = Text(style=f"italic {WARM}")
            for style, piece in line:
                marked.append(piece, style=f"bold {BRASS}" if style else None)
            marked.append(cue)
            return marked
        return Text("")
