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
from textual.widgets import ContentSwitcher, Static, Tab, Tabs

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentFinished,
    AgentOutput,
    ClauseStarted,
    ConversationEnded,
    ConversationStarted,
    ExchangeRecorded,
    ListeningChanged,
    MindActivity,
    PartialTranscript,
    PlaybackChanged,
    ProposalResolved,
    QueueNoted,
    SdkRunRecorded,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    SystemStatusChanged,
    TranscriptionChanged,
    TurnProvisional,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    TurnWithdrawn,
    UserTextSubmitted,
    VadFrame,
)
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ui.agent_strip import AgentStrip
from jarvis.ui.agent_view import AgentView, header
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.die_plate import DiePlate
from jarvis.ui.layout_keys import KEY_M, LayoutKeys
from jarvis.ui.live_text import ROWS, LiveText
from jarvis.ui.message_box import MessageBox
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.status_bar import MARGIN, StatusBar
from jarvis.ui.status_line import PENDING, loading
from jarvis.ui.system_layouts import SystemLayouts
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.transcript_printer import ASSISTANT_LABEL, TranscriptPrinter
from jarvis.ui.transcript_view import LABEL_WIDTH, TranscriptView
from jarvis.ui.ui_sources import UiSources

VIEWS = ["brain", "transcript"]
OWNER = "You"
FUNCTION_VIEWS = {"voice": "transcript", "ear": "transcript"}
EVENTS = (
    VadFrame,
    PartialTranscript,
    TurnStateChanged,
    TurnRecorded,
    TurnProvisional,
    TurnWithdrawn,
    QueueNoted,
    ConversationEnded,
    ListeningChanged,
    MindActivity,
    TranscriptionChanged,
    SdkRunRecorded,
    ProposalResolved,
    ConversationStarted,
    ExchangeRecorded,
    PlaybackChanged,
    ClauseStarted,
    SpeechStarted,
    SpeechStopped,
    SystemStatusChanged,
    MuteToggleRequested,
    AgentChanged,
    AgentOutput,
    AgentFinished,
    AgentAsked,
)
CONTINUE = "Continue."
QUEUE_SIZE = 1024
POLL_S = 0.25
KEYS = (
    "esc view ↔ input · ←/→ views · ctrl+t/b tabs · ctrl+o fold tools · ctrl+r reload"
    " · ctrl+d quit"
)
AGENT_KEYS = "esc back · ctrl+x interrupt · ctrl+k stop · ctrl+e resume · ctrl+o fold tools"
MUTE_KEY = " · esc m mute"
PLACEHOLDER = "type to Jarvis · empty Enter stops speech"
TRANSCRIPT_MARGIN = 8
SCROLLBAR = 1
SLIDE_S = 0.15
FADE_S = 1.0


class JarvisTui(App[None]):
    """The main screen: the brain view with the die, the transcript view, and the input prompt.

    The header carries the name, the view tabs and the date and time; under it the `StatusBar`
    shows the state and the muted indicator on every view. Clicking the voice or ear block opens
    the transcript view. The transcript view ends in the live text: the owner's words as the
    speech-to-text transcribes them and Jarvis's words as it speaks, wrapped over at most three
    rows, the newest at the bottom, with the transcript scrolling up as the rows grow. No other
    view shows spoken or transcribed text.
    The brain view opens first, to the left of the transcript view. Turns draw under `You` and
    `Jarvis`; each tool call of System 1 draws as a one-line block that a click, Enter in the
    view or Ctrl-O (every block) opens and collapses.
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
    while the input line is focused and empty; Ctrl-T and Ctrl-B open the transcript and the
    brain view, and Ctrl-O opens or collapses every tool block. A printable key pressed in a view
    goes to the input line, and opening a block returns focus there.

    With `mute` set, which is voice mode, M pressed in a view toggles the owner's microphone mute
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
    Screen.booting #top, Screen.booting #status, Screen.booting #prompt, Screen.booting #keys {{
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
    #log, #agent {{ height: 1fr; }}
    #agent-head {{ height: 1; margin-bottom: 1; display: none; }}
    #agent {{ display: none; }}
    #prompt {{ height: auto; padding: 0 {MARGIN}; background: {BG}; }}
    #caret {{ width: 2; color: {BRASS}; }}
    MessageBox {{ border: none; height: auto; min-height: 1; max-height: 3; padding: 0;
        width: 1fr; background: {BG}; color: {INK}; }}
    MessageBox:focus {{ border: none; }}
    MessageBox .text-area--cursor-line {{ background: {BG}; }}
    #keys {{ height: auto; max-height: 2; color: {INK_FAINT}; padding: 0 {MARGIN};
        margin-bottom: 1; }}
    """
    BINDINGS = [
        Binding("ctrl+t", "view('transcript')", show=False, priority=True),
        Binding("ctrl+b", "view('brain')", show=False, priority=True),
        Binding("ctrl+d", "quit", show=False, priority=True),
        Binding("ctrl+c", "quit", show=False, priority=True),
        Binding("ctrl+r", "reload", show=False, priority=True),
        Binding("ctrl+o", "toggle_all_tools", show=False, priority=True),
        Binding("ctrl+x", "agent('interrupt')", show=False, priority=True),
        Binding("ctrl+k", "agent('stop')", show=False, priority=True),
        Binding("ctrl+e", "agent('resume')", show=False, priority=True),
        Binding("escape", "toggle_focus", show=False, priority=True),
        Binding("left", "step(-1)", show=False, priority=True),
        Binding("right", "step(1)", show=False, priority=True),
    ]

    def __init__(
        self,
        bus: EventBus,
        config: UiConfig,
        sources: UiSources,
        color_system: str,
        mute: Callable[[bool], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(driver_class=TerminalDriver)
        self._mute = mute
        if mute is not None:
            keys = LayoutKeys(SystemLayouts().translate).characters(KEY_M)
            self._bindings.bind(",".join(keys), "toggle_mute", show=False, priority=True)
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
        self.agent_view = AgentView(id="agent")
        self.strip = AgentStrip(id="strip")
        self._agents = sources.agents
        self._open: str | None = None
        self.bar = StatusBar(self.state, id="status")
        self._fps = config.fps
        self._bus = bus
        self._subscription: Subscription | None = None
        self._reducer = BrainReducer(config.show_partials)
        self._printer = TranscriptPrinter(OWNER)
        self._voice_turns: dict[str, TurnRecord] = {}
        self._turn_labels: dict[str, str] = {}
        self._polled: tuple[bool, str | None] | None = None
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
                yield Static("", id="agent-head")
                yield self.agent_view
                yield self.live
                yield self.strip
        with Horizontal(id="prompt"):
            yield Static("❯", id="caret")
            yield MessageBox(PLACEHOLDER, loading(self.state.systems), "input")
        yield Static(self._keys(), id="keys")

    def on_mount(self) -> None:
        """Focuses the input line, subscribes to the bus and starts the poll and the timer."""
        self.query_one(Tabs).can_focus = False
        self.query_one(MessageBox).focus()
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

    def action_toggle_all_tools(self) -> None:
        """Opens every tool block of the open pane, or collapses them all when all are open."""
        (self.agent_view if self._open else self.transcript).toggle_all_tools()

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
        field = self.query_one(MessageBox)
        current = self.query_one(ContentSwitcher).current or "brain"
        if self.focused is not field or field.value:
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
        """Moves focus between the input line and the current view.

        When the input line holds focus, the current view takes it; from any other widget the
        input line takes focus.
        """
        field = self.query_one(MessageBox)
        if self._open:
            self._close_agent()
            return
        current = self.query_one(ContentSwitcher).current
        if self.focused is self.transcript and self.strip.rows and current == "transcript":
            self.strip.focus()
            return
        if self.focused is not field:
            field.focus()
            return
        target = {"brain": "#plate", "transcript": "#log"}.get(current, f"#{current}")
        self.query_one(target).focus()

    def on_tabs_tab_activated(self, event: Tabs.TabActivated) -> None:
        """Opens the view of a clicked tab."""
        name = event.tab.id.removeprefix("tab-")
        if self.query_one(ContentSwitcher).current != name:
            self.show_view(name)

    def on_die_plate_opened(self, event: DiePlate.Opened) -> None:
        """Opens the view of an opened block and returns focus to the input line."""
        self.show_view(FUNCTION_VIEWS.get(event.function, "brain"))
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

    def on_message_box_submitted(self, event: MessageBox.Submitted) -> None:
        """Publishes a typed line, or a stop for an empty one, and records it as typed.

        With an agent open, a non-empty line goes to the agent as the owner's message.
        """
        if self._open:
            event.box.clear()
            if event.value.strip():
                self._act(self._agents.message(self._open, event.value.strip(), "owner"))
            return
        self.transcript.add_turn(OWNER, event.value)
        event.box.clear()
        text = event.value.strip()
        if text:
            self._bus.publish(UserTextSubmitted(ts=time.time(), text=text))
        else:
            self._bus.publish(StopRequested(ts=time.time(), source="key"))

    def action_agent(self, operation: str) -> None:
        """Interrupts, stops or resumes the open agent; resume sends the input line's text."""
        if not self._open:
            raise SkipAction()
        agent_id = self._open
        if operation == "resume":
            box = self.query_one(MessageBox)
            text = box.value.strip() or CONTINUE
            box.clear()
            self._act(self._agents.resume(agent_id, text, "owner"))
        else:
            self._act(getattr(self._agents, operation)(agent_id))

    def on_agent_strip_opened(self, event: AgentStrip.Opened) -> None:
        """Opens the agent of the chosen row in place of the transcript."""
        self.run_worker(
            self._open_agent(event.agent_id), name="agent-open", group="agent-open", exclusive=True
        )

    def on_agent_strip_deleted(self, event: AgentStrip.Deleted) -> None:
        """Deletes the confirmed agent and closes its view when it is open."""
        if self._open == event.agent_id:
            self._close_agent()
        self._act(self._agents.delete(event.agent_id))

    def _act(self, operation: Awaitable[None]) -> None:
        async def run() -> None:
            try:
                await operation
            except Exception as error:
                logger.warning("Agent operation failed: {}", error)
                line = Text(f"Agent: {error}", style=INK_DIM)
                (self.agent_view if self._open else self.transcript).add(line)

        self.run_worker(run(), name="agent-act")

    async def _open_agent(self, agent_id: str) -> None:
        record = self._agents.record(agent_id)
        entries = await self._agents.entries(agent_id)
        self.agent_view.show(record, entries)
        self._open = agent_id
        self._show_agent_pane(True)
        self.query_one(MessageBox).focus()
        self._redraw()

    def _close_agent(self) -> None:
        self._open = None
        self._show_agent_pane(False)
        self.query_one(MessageBox).focus()
        self._redraw()

    def _show_agent_pane(self, opened: bool) -> None:
        self.transcript.display = not opened
        self.live.display = not opened
        self.agent_view.display = opened
        self.query_one("#agent-head").display = opened
        self.query_one("#keys", Static).update(AGENT_KEYS if opened else self._keys())

    def _keys(self) -> str:
        return KEYS if self._mute is None else KEYS + MUTE_KEY

    def _agent_line(self, event: AgentChanged | AgentFinished | AgentAsked) -> str | None:
        match event:
            case AgentChanged(status="starting", agent_id=agent_id):
                record = self._agents.record(agent_id)
                verb = "resumes" if record.session_id else "starts"
                return f"Agent {record.name} {verb}: {' '.join(record.task.split())}"
            case AgentFinished(name=name):
                return f"Agent {name} finished"
            case AgentAsked(name=name, question=question):
                return f"Agent {name} asks: {question.question}"
        return None

    async def _follow(self) -> None:
        async for event in self._subscription:
            self._reducer.apply(self.state, event, time.monotonic())
            self.plate.wake()
            if isinstance(event, VadFrame):
                continue
            if isinstance(event, SystemStatusChanged):
                self.plate.restyle()
            match event:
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
                case ExchangeRecorded():
                    for call in self._printer.tool_calls(event):
                        self.transcript.add_tool(*call)
                case QueueNoted():
                    pass
                case AgentOutput(agent_id=agent_id, entry=entry):
                    if agent_id == self._open:
                        self.agent_view.add_entry(entry)
                    if entry.kind == "message":
                        name = self._agents.record(agent_id).name
                        sender = "You" if entry.sender == "owner" else "Jarvis"
                        self.transcript.add(f"{sender} → {name}: {entry.text}", dim=True)
                case AgentChanged() | AgentFinished() | AgentAsked():
                    line = self._agent_line(event)
                    if line is not None:
                        self.transcript.add(line, dim=True)
                case MuteToggleRequested():
                    if self._mute is not None:
                        await self.action_toggle_mute()
                case ConversationEnded() | TranscriptionChanged():
                    self.transcript.remove_provisional()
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
        self._show_agents()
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
        field.placeholder = PLACEHOLDER if open_ else ""
        if field.disabled == open_:
            field.disabled = not open_
            if open_:
                field.focus()

    def _show_agents(self) -> None:
        if self._agents is None:
            return
        records = self._agents.snapshot()
        self.strip.show(records, time.time())
        if self._open:
            current = next((r for r in records if r.agent_id == self._open), None)
            if current is not None:
                self.query_one("#agent-head", Static).update(header(current))

    def _redraw(self) -> None:
        self._show_status()
        self._show_agents()
        self._gate()
        self._show_live()
        for captions in self.query(DieCaptions):
            captions.redraw()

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
