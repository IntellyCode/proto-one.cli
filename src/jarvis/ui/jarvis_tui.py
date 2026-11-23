import asyncio
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TextIO

from loguru import logger
from rich.console import COLOR_SYSTEMS
from rich.text import Text
from textual.actions import SkipAction
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.events import Key
from textual.widgets import Button, ContentSwitcher, Static, Tab, Tabs

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    ClauseStarted,
    ConversationEnded,
    ConversationStarted,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    MindActivity,
    OffRecordChanged,
    PartialTranscript,
    PlaybackChanged,
    ProposalResolved,
    QueueNoted,
    ReadingPaused,
    SdkRunRecorded,
    SpeakerCorrected,
    SpeakerLabelled,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    SystemStatusChanged,
    TraceShown,
    TranscriptionChanged,
    TurnProvisional,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    TurnWithdrawn,
    UserTextSubmitted,
    VadFrame,
    WorkerEvent,
    WorkerStream,
)
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.die_plate import DiePlate
from jarvis.ui.layout_keys import KEY_M, LayoutKeys
from jarvis.ui.line_ui import PROMPT
from jarvis.ui.live_text import ROWS, LiveText
from jarvis.ui.message_box import MessageBox
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.status_bar import MARGIN, StatusBar
from jarvis.ui.status_line import PENDING, loading
from jarvis.ui.system_layouts import SystemLayouts
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.transcript_printer import (
    ASSISTANT_LABEL,
    USER_LABEL,
    TranscriptPrinter,
)
from jarvis.ui.transcript_view import LABEL_WIDTH, TranscriptView
from jarvis.ui.ui_sources import UiSources
from jarvis.ui.work_view import WorkView
from jarvis.ui.worker_digest import WorkerDigest
from jarvis.ui.worker_feed_view import WorkerFeedView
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
    TurnProvisional,
    TurnWithdrawn,
    QueueNoted,
    ConversationEnded,
    WorkerEvent,
    WorkerStream,
    HeartbeatTicked,
    ListeningChanged,
    MaintenanceFinished,
    MindActivity,
    TranscriptionChanged,
    OffRecordChanged,
    ReadingPaused,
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
    SpeakerCorrected,
    MuteToggleRequested,
)
QUEUE_SIZE = 1024
POLL_S = 0.25
RECENT_S = 7 * 24 * 3600
KEYS = (
    "esc map ↔ input · ←/→ views · ⏎ open worker · "
    "ctrl+t/b/w tabs · ctrl+r reload · ctrl+d quit"
)
WORKER_PLACEHOLDER = "message {core} · it reads it at its next step · esc back"
AGENT_PLACEHOLDER = "message {core} for sub-agent {label} · ↑↓ ⏎ agents · esc back"
AGENT_ADDRESS = 'For your sub-agent "{label}": {text}'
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
    opening a block returns focus there. On the work page the worker list takes the arrows,
    Right expands the selected row and Left folds it, and a click on a row's status
    column expands or folds it; Tab moves between the live list and the Recent list of ended
    tasks, where `r` resumes the selected task through `resume_worker` and the line it returns
    shows as a notice. `recent_workers` returns the events of the tasks that ended within the
    last `RECENT_S` seconds, newest first, and is read when the app starts and on every
    `WorkerEvent`; a once-a-second timer advances the run times on the work and worker pages.
    Enter, a click or a double-click on a row opens the live worker view, where the input line
    sends to that worker, Esc or Back returns to the work page, and the left and right arrows
    move the input cursor. Once the worker launches sub-agents, an agent line lists them; with
    the input line empty, Up and Down move along it, Enter opens the agent under the cursor, and
    Esc returns from a sub-agent to its worker. A line typed with a sub-agent open goes to the
    worker, addressed to that sub-agent.

    With `mute` set, which is voice mode, M pressed in a view toggles the owner's microphone mute
    and calls `mute` with the new state; the header then shows the muted indicator and the
    audio ADC and its caption show the muted microphone. While the mind reports a lost
    connection on its latest turn, read on the poll, the header flags `TROUBLE` and the ear
    caption shows its trouble state. Both clear on the poll after the next reply starts. M
    pressed in the input line types, and so does M anywhere without `mute`. Mute is off at
    launch. `message_worker` sends the owner's words to a worker and returns the line shown
    under them.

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
    Screen.booting #top, Screen.booting #status, Screen.booting MessageBox, Screen.booting #keys {{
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
    MessageBox {{ border: none; height: auto; min-height: 1; max-height: 3; padding: 0 {MARGIN};
        background: {BG}; color: {INK}; }}
    MessageBox:focus {{ border: none; }}
    MessageBox .text-area--cursor-line {{ background: {BG}; }}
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
        Binding("up", "agent(-1)", show=False),
        Binding("down", "agent(1)", show=False),
    ]

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        sources: UiSources,
        color_system: str,
        mute: Callable[[bool], Awaitable[None]] | None = None,
        message_worker: Callable[[str, str], Awaitable[str]] | None = None,
        resume_worker: Callable[[str], Awaitable[str]] | None = None,
        recent_workers: Callable[[float], Awaitable[list[WorkerEvent]]] | None = None,
    ) -> None:
        super().__init__(driver_class=TerminalDriver)
        self._mute = mute
        if mute is not None:
            keys = LayoutKeys(SystemLayouts().translate).characters(KEY_M)
            self._bindings.bind(",".join(keys), "toggle_mute", show=False, priority=True)
        self._message_worker = message_worker
        self._resume_worker = resume_worker
        self._recent_workers = recent_workers
        self._recent: list[WorkerEvent] = []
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
        self.worker = WorkerFeedView(sources.feed_size, id="worker")
        self.live = LiveText(id="live")
        self.bar = StatusBar(self.state, id="status")
        self._fps = config.fps
        self._bus = bus
        self._subscription: Subscription | None = None
        self._reducer = BrainReducer(config.show_partials)
        self._printer = TranscriptPrinter()
        self._voice_turns: dict[str, TurnRecord] = {}
        self._turn_labels: dict[str, str] = {}
        self._polled: tuple[bool, str | None] | None = None
        self._digests: dict[str, WorkerDigest] = {}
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
            yield WorkView(id="work")
            yield self.worker
        yield MessageBox(PLACEHOLDER, loading(self.state.systems), "input")
        yield Static(KEYS if self._mute is None else KEYS + MUTE_KEY, id="keys")

    def on_mount(self) -> None:
        """Focuses the input line, subscribes to the bus and starts the poll and the timer."""
        self.query_one(Tabs).can_focus = False
        self.query_one(MessageBox).focus()
        self._subscription = self._bus.subscribe(*EVENTS, queue_size=QUEUE_SIZE)
        self._seed_systems()
        self.run_worker(self._follow(), name="bus")
        self.set_interval(POLL_S, self._poll)
        self.set_interval(1 / self._fps, self._tick)
        self.set_interval(1.0, self._tick_worker)
        self._refresh_recent()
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
            span = (record.t_start, record.t_end) if record.channel == "voice" else None
            self.transcript.add_turn(self._printer.speaker(record), words, record.turn_id, span)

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
        """Opens the view `name`; the worker view closes."""
        self.worker.task_id = None
        self.query_one(ContentSwitcher).current = name
        self.query_one(Tabs).active = f"tab-{name}"
        self.plate.wake()
        self._redraw()

    def action_view(self, name: str) -> None:
        """Opens the view `name`."""
        self.show_view(name)

    def open_worker(self, task_id: str) -> None:
        """Opens the live worker view of `task_id`; the input line then talks to the worker."""
        self.worker.open(task_id, self._sources.feed(task_id))
        self.query_one(ContentSwitcher).current = "worker"
        self.query_one(MessageBox).focus()
        self._redraw()

    def close_worker(self) -> None:
        """Returns from the worker view to the work page with the worker list focused."""
        self.show_view("work")
        self.query_one(WorkerPicker).focus()

    def action_agent(self, delta: int) -> None:
        """Moves the worker view's agent cursor by `delta` while the input line is empty."""
        field = self.query_one(MessageBox)
        if self.query_one(ContentSwitcher).current != "worker" or field.value:
            raise SkipAction()
        self.worker.move(delta)

    def action_step(self, delta: int) -> None:
        """Moves `delta` views along the tabs while the input line is focused and empty.

        On the worker view the arrows move the cursor.
        """
        field = self.query_one(MessageBox)
        current = self.query_one(ContentSwitcher).current or "brain"
        if self.focused is not field or field.value or current == "worker":
            raise SkipAction()
        index = VIEWS.index(current)
        self.show_view(VIEWS[(index + delta) % len(VIEWS)])

    async def action_toggle_mute(self) -> None:
        """Toggles the owner's microphone mute in voice mode, drawn first; text mode types the key.

        The binding reaches this action from a view; the input line keeps M for typing.
        """
        if self._mute is None:
            raise SkipAction()
        self.state.user_muted = not self.state.user_muted
        self.plate.restyle()
        self._redraw()
        await self._mute(self.state.user_muted)

    def action_toggle_focus(self) -> None:
        """Returns from the worker view, and moves focus on every other view.

        When the input line holds focus, the current view takes it; from any other widget the
        input line takes focus.
        """
        if self.query_one(ContentSwitcher).current == "worker":
            if self.worker.back():
                self._redraw()
            else:
                self.close_worker()
            return
        field = self.query_one(MessageBox)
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
        current = self.query_one(ContentSwitcher).current
        if current != name and (current, name) != ("worker", "work"):
            self.show_view(name)

    def on_die_plate_opened(self, event: DiePlate.Opened) -> None:
        """Opens the view of an opened block and returns focus to the input line."""
        self.show_view(FUNCTION_VIEWS[event.function])
        self.query_one(MessageBox).focus()

    def on_key(self, event: Key) -> None:
        """Sends a printable key pressed outside the input line to the input line."""
        field = self.query_one(MessageBox)
        typing = event.is_printable and event.character and not field.disabled
        if typing and self.focused is not field:
            field.focus()
            field.insert(event.character)
            event.stop()

    def on_die_plate_selected(self, event: DiePlate.Selected) -> None:
        """Redraws the captions for the new selection."""
        for captions in self.query(DieCaptions):
            captions.redraw()

    def on_worker_picker_opened(self, event: WorkerPicker.Opened) -> None:
        """Opens the worker view of the opened row."""
        if self.worker.task_id != event.task_id:
            self.open_worker(event.task_id)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Returns from the worker view when Back is pressed."""
        if event.button.id == "worker-back":
            self.close_worker()

    def on_message_box_submitted(self, event: MessageBox.Submitted) -> None:
        """Publishes a typed line, or a stop for an empty one, and records it as typed.

        On the worker view a non-empty line goes to the worker, addressed to the open sub-agent
        when one is open, and an empty line opens the agent under the agent line's cursor.
        """
        on_worker = self.query_one(ContentSwitcher).current == "worker"
        if on_worker and not event.value.strip() and self.worker.enter():
            self._redraw()
            return
        if on_worker and event.value.strip():
            text = event.value.strip()
            event.box.clear()
            self.worker.note(text, "You")
            words = text if self.worker.agent is None else AGENT_ADDRESS.format(
                label=self.worker.label, text=text
            )
            self.run_worker(self._steer(self.worker.task_id, words), group="steer")
            return
        self.transcript.add_turn(USER_LABEL, PROMPT + event.value)
        event.box.clear()
        text = event.value.strip()
        if text:
            self._bus.publish(UserTextSubmitted(ts=time.time(), text=text))
        else:
            self._bus.publish(StopRequested(ts=time.time(), source="key"))

    def on_worker_picker_resume(self, event: WorkerPicker.Resume) -> None:
        """Resumes the ended task of the selected recent row."""
        event.stop()
        if self._resume_worker is not None:
            self.run_worker(self._resume(event.task_id), group="resume")

    async def _resume(self, task_id: str) -> None:
        try:
            line = await self._resume_worker(task_id)
        except Exception as error:
            logger.exception("Resume of {} failed", task_id)
            line = f"Resuming {task_id} failed: {error}"
        self.notify(line)

    def _refresh_recent(self) -> None:
        if self._recent_workers is not None:
            self.run_worker(self._load_recent(), group="recent", exclusive=True)

    async def _load_recent(self) -> None:
        self._recent = await self._recent_workers(time.time() - RECENT_S)
        if self.query_one(ContentSwitcher).current == "work":
            self._redraw()

    def _tick_worker(self) -> None:
        if self.query_one(ContentSwitcher).current == "worker":
            self.worker.head(self.state.workers.get(self.worker.task_id))

    async def _steer(self, task_id: str, text: str) -> None:
        try:
            line = await self._message_worker(task_id, text)
        except Exception as error:
            logger.exception("Message to {} failed", task_id)
            line = f"Sending to {task_id} failed: {error}"
        self.worker.note(line)

    async def _follow(self) -> None:
        async for event in self._subscription:
            self._reducer.apply(self.state, event, time.monotonic())
            self.plate.wake()
            if isinstance(event, VadFrame):
                continue
            if isinstance(event, WorkerEvent):
                self._refresh_recent()
            if isinstance(event, SystemStatusChanged):
                self.plate.restyle()
            match event:
                case WorkerStream() as entry:
                    self._digests.setdefault(entry.task_id, WorkerDigest()).add(entry)
                    self.worker.add(entry)
                case TurnRecorded(record=record) if record.channel == "voice":
                    self._voice_turns[record.turn_id] = record
                    self._turn_labels[record.turn_id] = self._printer.speaker(record)
                    self.transcript.add_turn(
                        self._turn_labels[record.turn_id],
                        self._marked(record),
                        record.turn_id,
                        (record.t_start, record.t_end),
                        record.utterance_id,
                    )
                    self.transcript.remove_provisional()
                case TurnProvisional(utterance_id=utterance_id) if (
                    utterance_id in self.state.dictated
                ):
                    pass
                case TurnProvisional(utterance_id=utterance_id, text=text):
                    label = self._printer.live_label(utterance_id)
                    self.transcript.add_provisional(utterance_id, label, text)
                case SpeakerLabelled(utterance_id=utterance_id):
                    self._printer.format(event)
                    self._relabel(utterance_id)
                case QueueNoted():
                    pass
                case MuteToggleRequested():
                    if self._mute is not None:
                        await self.action_toggle_mute()
                case ConversationEnded() | TranscriptionChanged():
                    self.transcript.remove_provisional()
                case SpeakerCorrected(turn_ids=turn_ids, display=display):
                    self._printer.format(event)
                    self._turn_labels.update(dict.fromkeys(turn_ids, display))
                    self.transcript.relabel(turn_ids, display)
                case _:
                    line = self._printer.format(event)
                    if line is not None:
                        self.transcript.add(line)
            self._redraw()

    def _relabel(self, utterance_id: str) -> None:
        """Shows the settled speaker of each voice turn of `utterance_id` that changed."""
        for turn_id, record in self._voice_turns.items():
            if record.utterance_id != utterance_id:
                continue
            label = self._printer.speaker(record)
            if label != self._turn_labels.get(turn_id):
                self._turn_labels[turn_id] = label
                self.transcript.relabel([turn_id], label)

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
        field = self.query_one(MessageBox)
        booting = loading(self.state.systems)
        open_ = not self.state.closing and not booting
        self.screen.set_class(booting, "booting")
        placeholder = PLACEHOLDER
        if self.query_one(ContentSwitcher).current == "worker" and self.worker.task_id:
            event = self.state.workers.get(self.worker.task_id)
            core = event.core if event is not None and event.core else self.worker.task_id
            placeholder = (
                WORKER_PLACEHOLDER.format(core=core)
                if self.worker.agent is None
                else AGENT_PLACEHOLDER.format(core=core, label=self.worker.label)
            )
        field.placeholder = placeholder if open_ else ""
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
        if current == "worker":
            self.worker.head(self.state.workers.get(self.worker.task_id))
        elif current == "work":
            self.query_one(WorkView).show(self.state, self._digests, self._recent)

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
            label = self._printer.live_label(next(reversed(state.partials), None))
            color, ink = WARM, WARM
            segments = []
            for utterance_id, text in state.partials.items():
                if segments:
                    segments.append(("", " "))
                corrections = state.partial_corrections.get(utterance_id, [])
                segments.extend(self._printer.live_segments(text, corrections))
        rows = self._printer.partial_rows(segments, width, ROWS) if segments else []
        follow = self.transcript.following
        if self.live.show(label, color, ink, rows) and follow:
            self.call_after_refresh(self.transcript.scroll_end, duration=SLIDE_S)
