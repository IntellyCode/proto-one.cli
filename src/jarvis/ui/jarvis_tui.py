import asyncio
import json
import re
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
from textual.events import Key, Resize, TextSelected
from textual.widgets import Button, ContentSwitcher, Static, Tab, Tabs

from jarvis.bus import EventBus
from jarvis.bus.subscription import Subscription
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentFinished,
    AgentOutput,
    ClauseStarted,
    ConversationStarted,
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
    ToolAnswered,
    ToolCalled,
    ToolRowsDropped,
    TranscriptionChanged,
    TurnProvisional,
    TurnReceived,
    TurnRecord,
    TurnRecorded,
    TurnStateChanged,
    TurnWithdrawn,
    UserTextSubmitted,
    VadFrame,
)
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ui.agent_summary import AgentSummaries
from jarvis.ui.agent_view import header
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.brief_block import BriefBlock
from jarvis.ui.die_captions import DieCaptions
from jarvis.ui.die_plate import DiePlate
from jarvis.ui.layout_keys import KEY_M, LayoutKeys
from jarvis.ui.live_text import ROWS, LiveText
from jarvis.ui.message_box import MessageBox
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.selection_copier import SelectionCopier
from jarvis.ui.snap_tabs import SnapTabs
from jarvis.ui.status_bar import MARGIN, StatusBar, margin_for
from jarvis.ui.status_line import PENDING, loading
from jarvis.ui.status_marks import asking
from jarvis.ui.system_layouts import SystemLayouts
from jarvis.ui.task_picker import TaskPicker
from jarvis.ui.tasks_pane import TasksPane
from jarvis.ui.terminal_driver import TerminalDriver
from jarvis.ui.tool_frame import RUNNING
from jarvis.ui.transcript_printer import ASSISTANT_LABEL, TranscriptPrinter
from jarvis.ui.transcript_view import JARVIS, LABEL_WIDTH, TranscriptView
from jarvis.ui.turn_block import GAP
from jarvis.ui.ui_sources import UiSources

VIEWS = ["brain", "transcript", "tasks"]
OWNER = "You"
FUNCTION_VIEWS = {"voice": "transcript", "ear": "transcript"}
EVENTS = (
    VadFrame,
    PartialTranscript,
    TurnStateChanged,
    TurnRecorded,
    TurnProvisional,
    TurnReceived,
    TurnWithdrawn,
    QueueNoted,
    ListeningChanged,
    MindActivity,
    TranscriptionChanged,
    SdkRunRecorded,
    ProposalResolved,
    ConversationStarted,
    ToolCalled,
    ToolAnswered,
    ToolRowsDropped,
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
QUEUE_SIZE = 1024
POLL_S = 0.25
KEYS = (
    "esc view ↔ input · ←/→ views · ctrl+t/b/g tabs · ctrl+o fold/unfold · ctrl+r reload"
    " · ctrl+d quit"
)
MUTE_KEY = " · esc m mute"
DELETE_ASK = "Delete {}? Press Delete again to confirm · any other action cancels"
PLACEHOLDER = "type to Jarvis · empty Enter stops speech"
NOW_WIDTH = 100
NARROW = 120
MARGINED = (
    ("#top", 0), ("#status", 0), ("#brain", 0), ("#transcript", 1), ("#prompt", 0),
    ("#keys", 0), ("#tasks", 1),
)
SLIDE_S = 0.15
FADE_S = 1.0
COPIED_S = 1.0


class JarvisTui(App[None]):
    """The main screen: the brain view with the die, the transcript view, and the input prompt.

    The header carries the name, the view tabs and the date and time; under it the `StatusBar`
    shows the state and the muted indicator on every view. Clicking the voice or ear block opens
    the transcript view. The transcript view ends in the live text: the owner's words as the
    speech-to-text transcribes them, and in text mode Jarvis's reply as it is written, wrapped over
    at most three rows, the newest at the bottom, with the transcript scrolling up as the rows
    grow. No other view shows spoken or transcribed text.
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
    #top {{ height: 2; margin-top: 1; background: {BG}; padding: 0 {MARGIN}; }}
    #brand {{ height: 1; }}
    #clock {{ height: 1; }}
    #brand {{ width: 14; color: {WARM}; text-style: bold; }}
    Tabs {{ width: 1fr; height: 2; background: {BG}; }}
    Tabs Tab {{ color: {INK_DIM}; padding: 0 2; height: 1; }}
    Tabs Tab.-active {{ color: {WARM}; text-style: bold; }}
    Tabs Tab.-working, Tabs Tab.-working.-active {{ color: {BRASS}; }}
    Tabs Underline {{ background: {BG}; color: {INK_FAINT}; }}
    Tabs Underline > .underline--bar {{ color: {BRASS}; background: {BG}; }}
    #clock {{ width: 20; color: {INK_DIM}; text-align: right; }}
    ContentSwitcher {{ height: 1fr; }}
    #brain {{ padding: 0 {MARGIN}; }}
    #die {{ height: 1fr; }}
    #transcript {{ padding: 1 {MARGIN}; }}
    #log, #agent {{ height: 1fr; }}
    #prompt {{ height: auto; padding: 0 {MARGIN}; background: {BG}; }}
    #caret {{ width: 2; color: {BRASS}; }}
    MessageBox {{ border: none; height: auto; min-height: 1; max-height: 3; padding: 0;
        width: 1fr; background: {BG}; color: {INK}; }}
    MessageBox:focus {{ border: none; }}
    MessageBox .text-area--cursor-line {{ background: {BG}; }}
    #keys {{ height: auto; max-height: 2; color: {INK_DIM}; padding: 0 {MARGIN};
        margin-bottom: 1; }}
    """
    BINDINGS = [
        Binding("ctrl+t", "view('transcript')", show=False, priority=True),
        Binding("ctrl+g", "view('tasks')", show=False, priority=True),
        Binding("ctrl+b", "view('brain')", show=False, priority=True),
        Binding("ctrl+d", "quit", show=False, priority=True),
        Binding("ctrl+c", "quit", show=False, priority=True),
        Binding("ctrl+r", "reload", show=False, priority=True),
        Binding("ctrl+o", "toggle_all_tools", show=False, priority=True),
        Binding("ctrl+x", "agent('interrupt')", show=False, priority=True),
        Binding("ctrl+k", "agent('stop')", show=False, priority=True),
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
        self.tasks = TasksPane(id="tasks")
        self.agent_view = self.tasks.agent_view
        self._summaries = AgentSummaries()
        self._blocks: dict[str, int] = {}
        self._calls: dict[str, tuple[int, str, str]] = {}
        self._current = False
        self._pending = False
        self._reply: str | None = None
        self._earlier: list[str] = []
        self._outcomes: dict[str, str] = {}
        self._agents = sources.agents
        self._open: str | None = None
        self._brief_open = False
        self._copier = None if sources.clipboard is None else SelectionCopier(sources.clipboard)
        self._confirm: str | None = None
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
        self._margin = MARGIN

    def _seed_systems(self) -> None:
        self.state.systems = dict(self._sources.systems())
        self.state.reported_at = {
            name: 0.0 for name, status in self.state.systems.items() if status.status not in PENDING
        }

    def compose(self) -> ComposeResult:
        """Yields the header, the views, the input line and the key line."""
        with Horizontal(id="top"):
            yield Static("Jarvis", id="brand")
            yield SnapTabs(*[Tab(view.capitalize(), id=f"tab-{view}") for view in VIEWS])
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
            yield self.tasks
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
        """Opens every tool block of the shown pane, or collapses them all when all are open."""
        if self._agent_shown():
            self._brief_open = not self._brief_open
            self._show_brief()
            self.agent_view.toggle_all_tools()
        elif self.query_one(ContentSwitcher).current == "tasks":
            self.tasks.table.toggle_expand()
        else:
            self.transcript.toggle_all_tools()

    def on_brief_block_clicked(self, event: BriefBlock.Clicked) -> None:
        """Unfolds or folds the Brief block alone."""
        self._brief_open = not self._brief_open
        self._show_brief()

    def on_text_selected(self, event: TextSelected) -> None:
        """Copies the mouse selection to the clipboard and notes `copied` in the status bar."""
        if self._copier is not None and self._copier.copy(self.screen):
            self.bar.notify("copied", time.monotonic() + COPIED_S)
            state = self.screen._select_state
            self.set_timer(COPIED_S, lambda: self._release(state))

    def _release(self, state: object) -> None:
        if self.screen_stack and self.screen._select_state is state:
            self.screen.clear_selection()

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
        self._confirm = None
        field = self.query_one(MessageBox)
        if name == "tasks" and not self._open:
            self.tasks.table.focus()
        elif self.focused is self.tasks.table:
            field.focus()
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
        if self._agent_shown():
            self._close_agent()
            return
        current = self.query_one(ContentSwitcher).current
        if self.focused is not field:
            field.focus()
            return
        target = {"brain": "#plate", "transcript": "#log", "tasks": "#task-table"}[current]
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
        table_key = self.focused is self.tasks.table and event.key in TaskPicker.KEYS
        if typing and not table_key and self.focused is not field:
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
        if self._agent_shown():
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
        """Interrupts or stops the open agent or the selected card or row of the Tasks page."""
        agent_id = self._open if self._agent_shown() else self.tasks.table.selected_id
        if agent_id is None or (self.focused is not self.tasks.table and not self._agent_shown()):
            raise SkipAction()
        self._operate(operation, agent_id)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Closes the open agent when its `← Back` button is pressed."""
        if event.button.id == "agent-back":
            self._close_agent()

    def on_task_picker_operated(self, event: TaskPicker.Operated) -> None:
        """Runs the operation the table asked for on its agent."""
        self._operate(event.operation, event.agent_id)

    def on_task_picker_selected(self, event: TaskPicker.Selected) -> None:
        """Cancels a pending deletion when the selection moves."""
        self._confirm = None
        self._show_hint()

    def _operate(self, operation: str, agent_id: str) -> None:
        """Runs `operation` on agent `agent_id`; a deletion waits for its second request."""
        if operation == "delete":
            if self._confirm != agent_id:
                self._confirm = agent_id
                self._show_hint()
                return
            if self._open == agent_id:
                self._close_agent()
            self._act(self._agents.delete(agent_id))
        elif operation == "open":
            self.run_worker(
                self._open_agent(agent_id), name="agent-open", group="agent-open", exclusive=True
            )
        else:
            self._act(getattr(self._agents, operation)(agent_id))
        self._confirm = None
        self._show_hint()

    def _show_brief(self) -> None:
        if self._open:
            self.tasks.brief(self._agents.record(self._open).task, self._brief_open)

    def _show_hint(self) -> None:
        label = None if self._confirm is None else self._agents.record(self._confirm).label
        self.tasks.hint(None if label is None else DELETE_ASK.format(label))

    def _agent_shown(self) -> bool:
        return self._open is not None and self.query_one(ContentSwitcher).current == "tasks"

    def _act(self, operation: Awaitable[None]) -> None:
        async def run() -> None:
            try:
                await operation
            except Exception as error:
                logger.warning("Agent operation failed: {}", error)
                line = Text(f"Agent: {error}", style=INK_DIM)
                (self.agent_view if self._agent_shown() else self.transcript).add(line)

        self.run_worker(run(), name="agent-act")

    async def _open_agent(self, agent_id: str) -> None:
        record = self._agents.record(agent_id)
        entries = await self._agents.entries(agent_id)
        brief = entries[0] if entries else None
        if brief and brief.kind == "message" and brief.text.strip() == record.task.strip():
            entries = entries[1:]
        self.agent_view.show(record.label, entries)
        self._open = agent_id
        self._confirm = None
        self._brief_open = False
        self._show_brief()
        self.tasks.show_agent(True)
        self.query_one(MessageBox).focus()
        self._redraw()

    def _close_agent(self) -> None:
        self._open = None
        self._confirm = None
        self.tasks.show_agent(False)
        self.tasks.table.focus()
        self._show_hint()
        self._redraw()

    def _keys(self, width: int | None = None) -> str:
        width = self.size.width if width is None else width
        if width and width < NARROW:
            return "? keys"
        return KEYS if self._mute is None else KEYS + MUTE_KEY

    def on_resize(self, event: Resize) -> None:
        """Sets the side margins for the new width and shows the key line that fits."""
        self._margin = margin_for(event.size.width)
        for selector, vertical in MARGINED:
            for widget in self.query(selector):
                widget.styles.padding = (vertical, self._margin)
        for keys in self.query("#keys").results(Static):
            keys.update(self._keys(event.size.width))
            self._redraw()

    def _tool_called(self, event: ToolCalled) -> None:
        """Draws the running block of a tool call; an agent tool names its core in the header."""
        _, core = self._agent_of(event.name, event.args, "")
        name = event.name if core is None else f"{event.name} · Core {core}"
        label = ""
        if self._reply is not None:
            self._current = True
        elif not self._current:
            label = JARVIS
            self._current = True
            self._pending = True
        number = self.transcript.add_tool(name, event.args, RUNNING, label)
        self._calls[event.call_id] = (number, event.name, event.args)

    def _tool_answered(self, event: ToolAnswered) -> None:
        """Completes the block of a tool call with its result; an agent start keeps its outcome."""
        if event.call_id not in self._calls:
            return
        number, name, args = self._calls.pop(event.call_id)
        shown = event.result
        if event.failed and not shown.lower().startswith("error"):
            shown = f"Error: {shown}"
        agent_id, core = self._agent_of(name, args, shown)
        header = name if core is None else f"{name} · Core {core}"
        if name == "agent_start" and agent_id:
            self._blocks[agent_id] = number
            shown = self._outcomes.get(agent_id, shown)
        self.transcript.set_tool_result(number, shown, name=header)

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

    def _outcome(self, event: AgentChanged | AgentFinished | AgentAsked) -> str | None:
        try:
            label = self._agents.record(event.agent_id).label
        except ValueError:
            return None
        match event:
            case AgentChanged(status="starting"):
                return f"{label} runs"
            case AgentChanged(status="stopped" | "failed" as status):
                return f"{label} {status}"
            case AgentFinished():
                return f"{label} finished"
            case AgentAsked():
                return f"{label} asks"
        return None

    async def _follow(self) -> None:
        async for event in self._subscription:
            was_generating = self.state.generating
            self._reducer.apply(self.state, event, time.monotonic())
            if self.state.generating and not was_generating:
                self._current = False
                self._pending = False
            self.plate.wake()
            if isinstance(event, VadFrame):
                continue
            if isinstance(event, SystemStatusChanged):
                self.plate.restyle()
            match event:
                case TurnRecorded(record=record) if record.channel == "voice":
                    self._voice_turns[record.turn_id] = record
                    self._turn_labels[record.turn_id] = self._printer.speaker(record)
                    if record.speaker == "assistant" and self._reply is not None:
                        for earlier in self._earlier:
                            self.transcript.remove_reply(earlier)
                        self._earlier.clear()
                        self.transcript.add_turn(
                            "" if self._pending else self._turn_labels[record.turn_id],
                            self._marked(record),
                            record.turn_id,
                            None if self._pending else (record.t_start, record.t_end),
                            self._reply,
                            "" if self._pending else None,
                        )
                        self._reply = None
                        self._pending = False
                    elif record.speaker == "assistant" and self._pending:
                        self.transcript.add_turn(
                            "", self._marked(record), record.turn_id, None, None, ""
                        )
                        self._pending = False
                    else:
                        self.transcript.add_turn(
                            self._turn_labels[record.turn_id],
                            self._marked(record),
                            record.turn_id,
                            (record.t_start, record.t_end),
                            record.utterance_id,
                        )
                    if record.speaker == "assistant":
                        self._current = True
                    self.transcript.remove_provisional()
                case ClauseStarted() if not self.state.typing:
                    if self._reply not in (None, event.utterance_id):
                        self._earlier.append(self._reply)
                    self._reply = event.utterance_id
                    self._show_reply()
                case TurnProvisional(utterance_id=utterance_id) if (
                    utterance_id in self.state.dictated
                ):
                    pass
                case TurnProvisional(utterance_id=utterance_id, text=text):
                    label = self._printer.live_label(utterance_id)
                    self.transcript.add_provisional(utterance_id, label, text)
                case TurnReceived(utterance_id=utterance_id):
                    self.transcript.mark_received(utterance_id)
                case ToolCalled():
                    self._tool_called(event)
                case ToolAnswered():
                    self._tool_answered(event)
                case ToolRowsDropped(call_ids=call_ids):
                    for call_id in call_ids:
                        if call_id in self._calls:
                            self.transcript.remove_tool(self._calls.pop(call_id)[0])
                case QueueNoted():
                    pass
                case AgentOutput(agent_id=agent_id, entry=entry):
                    self._summaries.note(agent_id, entry)
                    if agent_id == self._open:
                        self.agent_view.add_entry(entry)
                case AgentChanged() | AgentFinished() | AgentAsked():
                    self._note_outcome(event)
                case MuteToggleRequested():
                    if self._mute is not None:
                        await self.action_toggle_mute()
                case TranscriptionChanged():
                    self.transcript.remove_provisional()
                case _:
                    line = self._printer.format(event)
                    if line is not None:
                        self.transcript.add(line)
            self._redraw()

    def _note_outcome(self, event: AgentChanged | AgentFinished | AgentAsked) -> None:
        """Shows the outcome of an agent in its start block, now or when the block appears."""
        outcome = self._outcome(event)
        if outcome is None:
            return
        self._outcomes[event.agent_id] = outcome
        if event.agent_id in self._blocks:
            self.transcript.set_tool_result(self._blocks[event.agent_id], outcome)

    def _poll(self) -> None:
        self.state.connection_trouble = self._sources.connection_trouble()
        if self.state.turn_state in SPEAKING:
            self.state.clause = self._sources.clause() or self.state.clause
        polled = (self.state.connection_trouble, self.state.clause)
        if polled != self._polled:
            self._polled = polled
            self._redraw()

    def _tick(self) -> None:
        if not self.is_running:
            return
        self._show_status()
        self._show_agents()
        if self._copier is not None and self.screen_stack:
            self._copier.shade(self.screen)
        if self.state.reply:
            self._show_reply()

    def _show_reply(self) -> None:
        """Shows the words of Jarvis's reply spoken so far as its entry in the transcript."""
        if self._reply is not None:
            words = self._printer.revealed(
                self.state.reply, time.monotonic(), self._sources.chars_per_s
            )
            if words:
                label = "" if self._pending else ASSISTANT_LABEL
                self.transcript.show_reply(self._reply, label, words)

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
        target = PLACEHOLDER
        if self._agent_shown():
            try:
                target = f"type to {self._agents.record(self._open).label}"
            except ValueError:
                pass
        field.placeholder = target if open_ else ""
        if field.disabled == open_:
            field.disabled = not open_
            if open_:
                field.focus()

    def _show_agents(self) -> None:
        working = bool(self.state.running_agents)
        self.query("#tab-tasks").set_class(working, "-working")
        if self._agents is None:
            return
        records = self._agents.snapshot()
        self.state.titles = {r.agent_id: r.heading for r in records}
        self.state.asking = [r.agent_id for r in records if r.live and asking(r)]
        self.tasks.table.show(records, self._summaries, time.time())
        if self._confirm and self._confirm not in {record.agent_id for record in records}:
            self._confirm = None
            self._show_hint()
        if self._open:
            current = next((r for r in records if r.agent_id == self._open), None)
            if current is None:
                self._close_agent()
            else:
                self.tasks.head(header(current, time.time()))
                self.tasks.now(self._summaries.glance(current, NOW_WIDTH))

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
        left, column = self.transcript.column()
        width = column - LABEL_WIDTH - GAP
        if state.clause and state.typing:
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
        if self.live.show(label, color, ink, rows, left) and follow:
            self.call_after_refresh(self.transcript.scroll_end, duration=SLIDE_S)
