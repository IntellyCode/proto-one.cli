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
from textual.containers import Horizontal, Vertical
from textual.events import Key
from textual.widgets import ContentSwitcher, Input, OptionList, Static, Tab, Tabs

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    ClauseStarted,
    ConversationStarted,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    OffRecordChanged,
    PartialTranscript,
    PlaybackChanged,
    ProposalResolved,
    SdkRunRecorded,
    SpeakerLabelled,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    SystemStatusChanged,
    TraceShown,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
    WorkerStep,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.die_plate import DiePlate
from jarvis.ui.line_ui import PROMPT
from jarvis.ui.live_text import ROWS, LiveText
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.plate_view import PlateView
from jarvis.ui.status_bar import MARGIN, StatusBar
from jarvis.ui.status_line import PENDING, loading
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.transcript_printer import (
    ASSISTANT_LABEL,
    USER_LABEL,
    TranscriptPrinter,
)
from jarvis.ui.transcript_view import LABEL_WIDTH, TranscriptView
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.work_view import WorkView
from jarvis.ui.worker_picker import WorkerPicker

VIEWS = ["brain", "transcript", "work"]
FUNCTION_VIEWS = {
    "responder": "work",
    "hands": "work",
    "voice": "transcript",
    "ear": "transcript",
    "memory": "work",
    "sleep": "work",
    "self": "work",
    "eye": "work",
    "pulse": "work",
}
EVENTS = (
    VadFrame,
    PartialTranscript,
    TurnStateChanged,
    TurnRecorded,
    WorkerEvent,
    WorkerStep,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    OffRecordChanged,
    SdkRunRecorded,
    ProposalResolved,
    ConversationStarted,
    PlaybackChanged,
    ClauseStarted,
    SpeechStarted,
    SpeechStopped,
    SystemStatusChanged,
    TraceShown,
    SpeakerLabelled,
)
SPEAKING = frozenset({"answer_speaking", "interjecting"})
QUEUE_SIZE = 1024
POLL_S = 0.25
KEYS = (
    "esc map ↔ input · ←/→ views · ⏎/ctrl+← open worker · "
    "ctrl+t/b/w tabs · ctrl+r reload · ctrl+d quit"
)
MUTE_KEY = " · esc m mute"
PLACEHOLDER = "type to Jarvis · empty Enter stops speech"
TRANSCRIPT_MARGIN = 8
SCROLLBAR = 1
SLIDE_S = 0.15
FADE_S = 1.0


class JarvisTui(App[None]):
    """The brain view: the die with its captions, the transcript and work views, the input.

    The header carries the name, the view tabs and the date and time; under it the `StatusBar`
    shows the state and the muted indicator on every view. Clicking a block or caption opens
    its function's view. The transcript view ends in the live text: the owner's words as the
    speech-to-text transcribes them and Jarvis's words as it speaks, wrapped over at most three
    rows, the newest at the bottom, with the transcript scrolling up as the rows grow. No other
    view shows spoken or transcribed text.
    Words the lexicon corrected draw in bold brass, in the live text and in a voice user turn.
    The screen starts empty. Each system that reports makes its block appear, first as its name
    in grey and then with its enclosure; once the mind and the microphone report, the header and the
    input line appear, the blocks light up together and the input line opens and takes focus.
    A non-empty line publishes `UserTextSubmitted`, an empty line `StopRequested(source="key")`,
    and the transcript pane records the line as typed. Ctrl-R sets `reload_requested`, and
    `show_system` records a system line in the transcript. Ctrl-D or Ctrl-C sets `quit_requested`;
    `show_closing` then shows the brain view while each system that closes darkens its block,
    and `fade` dims the whole screen into the background.

    Keys: Esc moves focus between the input line and the current view; ← and → change view
    while the input line is focused and empty; Ctrl-T, Ctrl-B and Ctrl-W open the transcript,
    the brain and the work view. A printable key pressed in a view goes to the input line, and
    opening a block returns focus there.

    With `mute` set, which is voice mode, M pressed in a view toggles Denis's microphone mute
    and calls `mute` with the new state; the header then shows the muted indicator and the
    audio ADC and its caption show the muted microphone. While the mind reports a lost
    connection on its latest turn, read on the poll, the header flags `TROUBLE` and the ear
    caption shows its trouble state. Both clear on the poll after the next reply starts. M
    pressed in the input line types, and so does M anywhere without `mute`. Mute is off at
    launch.

    One subscription of `QUEUE_SIZE` events feeds the `BrainReducer`; every event wakes the
    plate's frame timer and every event apart from `VadFrame` redraws the open view and those of
    the captions, the live text and the status bar whose content changed. A timer at the plate's
    fps redraws the status bar and the clock, which carry the spinner. A poll every `POLL_S`
    seconds reads the clause being spoken and the mind's connection trouble, and redraws when
    either changed. Frames go to `terminal`, the process's stderr unless the caller sets
    another stream on the terminal before the run.
    """

    CSS = f"""
    Screen {{ background: {BG}; color: {INK}; }}
    Screen.booting #top, Screen.booting #status, Screen.booting Input, Screen.booting #keys {{
        visibility: hidden;
    }}
    #top {{ height: 1; margin-top: 1; background: {BG}; padding: 0 {MARGIN}; }}
    #brand {{ width: 14; color: {WARM}; text-style: bold; }}
    Tabs {{ width: 1fr; height: 1; background: {BG}; }}
    Tabs Tab {{ color: {INK_DIM}; padding: 0 2; height: 1; }}
    Tabs Tab.-active {{ color: {WARM}; text-style: bold; }}
    Tabs Underline {{ display: none; }}
    #clock {{ width: 20; color: {INK_DIM}; text-align: right; }}
    ContentSwitcher {{ height: 1fr; }}
    #brain {{ padding: 0 {MARGIN}; }}
    #die {{ height: 1fr; }}
    #transcript {{ padding: 1 {TRANSCRIPT_MARGIN}; }}
    #log {{ height: 1fr; }}
    Input {{ border: none; height: 1; padding: 0 {MARGIN}; background: {BG}; color: {INK}; }}
    Input:focus {{ border: none; }}
    #keys {{ height: auto; max-height: 2; color: {INK_FAINT}; padding: 0 {MARGIN};
        margin-bottom: 1; }}
    """
    BINDINGS = [
        Binding("ctrl+t", "view('transcript')", show=False, priority=True),
        Binding("ctrl+b", "view('brain')", show=False, priority=True),
        Binding("ctrl+w", "view('work')", show=False, priority=True),
        Binding("ctrl+d", "quit", show=False, priority=True),
        Binding("ctrl+c", "quit", show=False, priority=True),
        Binding("ctrl+r", "reload", show=False, priority=True),
        Binding("escape", "toggle_focus", show=False, priority=True),
        Binding("left", "step(-1)", show=False, priority=True),
        Binding("right", "step(1)", show=False, priority=True),
        Binding("m,M", "toggle_mute", show=False, priority=True),
        Binding("ctrl+left", "open_worker", show=False, priority=True),
    ]

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        sources: UiSources,
        color_system: str,
        mute: Callable[[bool], Awaitable[None]] | None = None,
        open_worker: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(driver_class=TerminalDriver)
        self._mute = mute
        self._open_worker = open_worker
        self._sources = sources
        self.console._color_system = COLOR_SYSTEMS[color_system]
        self.terminal: TextIO = sys.__stderr__
        self.quit_requested = asyncio.Event()
        self.reload_requested = asyncio.Event()
        self.state = BrainState()
        self._seed_systems()
        self.state.playing = sources.playing()
        self.plate = DiePlate(self.state, config.fps, id="plate")
        self.transcript = TranscriptView(id="log")
        self.live = LiveText(id="live")
        self.bar = StatusBar(self.state, id="status")
        self._fps = config.fps
        self._bus = bus
        self._subscription: Subscription | None = None
        self._reducer = BrainReducer(config.show_partials)
        self._printer = TranscriptPrinter()
        self._polled: tuple[bool, str | None] | None = None
        self._steps: dict[str, str] = {}
        self._clock = ""

    def _seed_systems(self) -> None:
        self.state.systems = dict(self._sources.systems())
        self.state.reported_at = {
            name: 0.0 for name, status in self.state.systems.items() if status.status not in PENDING
        }

    def compose(self) -> ComposeResult:
        """Yields the header, the views, the input line and the key line."""
        with Horizontal(id="top"):
            yield Static("Jarvis", id="brand")
            yield Tabs(*[Tab(view.capitalize(), id=f"tab-{view}") for view in VIEWS])
            yield Static("", id="clock")
        yield self.bar
        with ContentSwitcher(initial="brain"):
            with Vertical(id="brain"):
                with Horizontal(id="die"):
                    yield DieCaptions("left", self.plate)
                    yield self.plate
                    yield DieCaptions("right", self.plate)
            with Vertical(id="transcript"):
                yield self.transcript
                yield self.live
            with Vertical(id="work"):
                yield WorkerPicker(id="workers")
                yield WorkView(id="work-page")
        yield Input(placeholder=PLACEHOLDER, disabled=loading(self.state.systems), id="input")
        yield Static(KEYS if self._mute is None else KEYS + MUTE_KEY, id="keys")

    def on_mount(self) -> None:
        """Focuses the input line, subscribes to the bus and starts the poll and the timer."""
        self.query_one(Tabs).can_focus = False
        self.query_one(Input).focus()
        self._subscription = self._bus.subscribe(*EVENTS, queue_size=QUEUE_SIZE)
        self._seed_systems()
        self.run_worker(self._follow(), name="bus")
        self.set_interval(POLL_S, self._poll)
        self.set_interval(1 / self._fps, self._tick)
        self._redraw()

    def on_unmount(self) -> None:
        """Closes the bus subscription when it is set."""
        if self._subscription is not None:
            self._subscription.close()

    def write(self, text: str) -> None:
        """Records one clause of Jarvis's speech in the transcript."""
        self.transcript.add_turn(ASSISTANT_LABEL, text)

    async def action_quit(self) -> None:
        """Sets `quit_requested`; the app runs on until its owner exits it."""
        self.quit_requested.set()

    async def action_reload(self) -> None:
        """Sets `reload_requested`; the app's owner decides when the reload runs."""
        self.reload_requested.set()

    def show_system(self, text: str) -> None:
        """Records `text` as a system line in the transcript and opens the transcript view."""
        self.transcript.add(text, dim=True)
        self.show_view("transcript")

    def show_history(self, records: list[TurnRecord]) -> None:
        """Records the earlier turns of the conversation in the transcript, oldest first."""
        for record in records:
            words = self._marked(record) if record.channel == "voice" else record.text
            self.transcript.add_turn(self._printer.speaker(record), words)

    def show_closing(self) -> None:
        """Shows the brain view in its closing state; the input line closes."""
        self.state.closing = True
        self.state.closing_from = len(self.state.passes)
        self.plate.restyle()
        self.show_view("brain")

    async def fade(self) -> None:
        """Dims every part of the screen into the background over `FADE_S` seconds."""
        if not self.screen_stack:
            return
        for widget in self.screen.children:
            widget.styles.animate("opacity", 0.0, duration=FADE_S, easing="in_out_cubic")
        await self.animator.wait_until_complete()

    def show_view(self, name: str) -> None:
        """Opens the view `name`."""
        self.query_one(ContentSwitcher).current = name
        self.query_one(Tabs).active = f"tab-{name}"
        self.plate.wake()
        self._redraw()

    def action_view(self, name: str) -> None:
        """Opens the view `name`."""
        self.show_view(name)

    def action_step(self, delta: int) -> None:
        """Moves `delta` views along the tabs while the input line is focused and empty."""
        field = self.query_one(Input)
        if self.focused is not field or field.value:
            raise SkipAction()
        current = VIEWS.index(self.query_one(ContentSwitcher).current or "brain")
        self.show_view(VIEWS[(current + delta) % len(VIEWS)])

    async def action_toggle_mute(self) -> None:
        """Toggles Denis's microphone mute in voice mode, drawn first; in text mode the key types.

        The binding reaches this action from a view; the input line keeps M for typing.
        """
        if self._mute is None:
            raise SkipAction()
        self.state.user_muted = not self.state.user_muted
        self.plate.restyle()
        self._redraw()
        await self._mute(self.state.user_muted)

    def action_toggle_focus(self) -> None:
        """Moves focus between the input line and the current view."""
        field = self.query_one(Input)
        if self.focused is not field:
            field.focus()
            return
        current = self.query_one(ContentSwitcher).current
        target = {"brain": "#plate", "transcript": "#log", "work": "#workers"}.get(
            current, f"#{current}"
        )
        self.query_one(target).focus()

    def on_tabs_tab_activated(self, event: Tabs.TabActivated) -> None:
        """Opens the view of a clicked tab."""
        name = event.tab.id.removeprefix("tab-")
        if self.query_one(ContentSwitcher).current != name:
            self.show_view(name)

    def on_die_plate_opened(self, event: DiePlate.Opened) -> None:
        """Opens the view of an opened block and returns focus to the input line."""
        self.show_view(FUNCTION_VIEWS[event.function])
        self.query_one(Input).focus()

    def on_key(self, event: Key) -> None:
        """Sends a printable key pressed outside the input line to the input line."""
        field = self.query_one(Input)
        typing = event.is_printable and event.character and not field.disabled
        if typing and self.focused is not field:
            field.focus()
            field.insert_text_at_cursor(event.character)
            event.stop()

    def on_die_plate_selected(self, event: DiePlate.Selected) -> None:
        """Redraws the captions for the new selection."""
        for captions in self.query(DieCaptions):
            captions.redraw()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Starts opening the worker of the selected picker row and returns."""
        if self._open_worker is not None and event.option.id is not None:
            self._open_worker(event.option.id)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Enables `open_worker` on the work page only; every other action stays enabled."""
        if action == "open_worker":
            return self.query_one(ContentSwitcher).current == "work"
        return True

    def action_open_worker(self) -> None:
        """Starts opening the highlighted worker of the work page and returns."""
        option = self.query_one(WorkerPicker).highlighted_option
        if self._open_worker is not None and option is not None and option.id is not None:
            self._open_worker(option.id)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Publishes a typed line, or a stop for an empty one, and records it as typed."""
        self.transcript.add_turn(USER_LABEL, PROMPT + event.value)
        event.input.clear()
        text = event.value.strip()
        if text:
            self._bus.publish(UserTextSubmitted(ts=time.time(), text=text))
        else:
            self._bus.publish(StopRequested(ts=time.time(), source="key"))

    async def _follow(self) -> None:
        async for event in self._subscription:
            self._reducer.apply(self.state, event, time.monotonic())
            self.plate.wake()
            if isinstance(event, VadFrame):
                continue
            if isinstance(event, SystemStatusChanged):
                self.plate.restyle()
            match event:
                case WorkerStep(task_id=task_id, line=line):
                    self._steps[task_id] = line
                case TurnRecorded(record=record) if record.channel == "voice":
                    self.transcript.add_turn(self._printer.speaker(record), self._marked(record))
                case _:
                    line = self._printer.format(event)
                    if line is not None:
                        self.transcript.add(line)
            self._redraw()

    def _poll(self) -> None:
        self.state.connection_trouble = self._sources.connection_trouble()
        if self.state.turn_state in SPEAKING:
            self.state.clause = self._sources.clause() or self.state.clause
        polled = (self.state.connection_trouble, self.state.clause)
        if polled != self._polled:
            self._polled = polled
            self._redraw()

    def _tick(self) -> None:
        self._show_status()
        if self.state.reply:
            self._show_live()

    def _show_status(self) -> None:
        self.bar.show(time.monotonic())
        clock = datetime.now().strftime("%a %-d %b  %H:%M")
        if clock != self._clock:
            self._clock = clock
            self.query_one("#clock", Static).update(clock)

    def _gate(self) -> None:
        field = self.query_one(Input)
        booting = loading(self.state.systems)
        open_ = not self.state.closing and not booting
        self.screen.set_class(booting, "booting")
        field.placeholder = PLACEHOLDER if open_ else ""
        if field.disabled == open_:
            field.disabled = not open_
            if open_:
                field.focus()

    def _redraw(self) -> None:
        self._show_status()
        self._gate()
        self._show_live()
        for captions in self.query(DieCaptions):
            captions.redraw()
        current = self.query_one(ContentSwitcher).current
        if current not in ("brain", "transcript", None):
            page = "#work-page" if current == "work" else f"#{current}"
            self.query_one(page, PlateView).show(self.state)
            if current == "work":
                self.query_one(WorkerPicker).show(self.state.workers, self._steps)

    def _marked(self, record: TurnRecord) -> Text:
        marked = Text(style=INK)
        for style, piece in self._printer.segments(record.text, record.corrections):
            marked.append(piece, style=f"bold {BRASS}" if style else None)
        return marked

    def _show_live(self) -> None:
        state = self.state
        width = self.size.width - 2 * TRANSCRIPT_MARGIN - SCROLLBAR - LABEL_WIDTH - 2
        if state.reply:
            label, color, ink = ASSISTANT_LABEL, STEEL, STEEL
            segments = [("", self._printer.revealed(state.reply, time.monotonic()))]
        elif state.clause:
            label, color, ink = ASSISTANT_LABEL, STEEL, STEEL
            segments = [("", state.clause)]
        else:
            label, color, ink = USER_LABEL, WARM, WARM
            segments = []
            for utterance_id, text in state.partials.items():
                if segments:
                    segments.append(("", " "))
                corrections = state.partial_corrections.get(utterance_id, [])
                segments.extend(self._printer.segments(text, corrections))
        rows = self._printer.partial_rows(segments, width, ROWS) if segments else []
        follow = self.transcript.is_vertical_scroll_end
        if self.live.show(label, color, ink, rows) and follow:
            self.call_after_refresh(self.transcript.scroll_end, duration=SLIDE_S)
