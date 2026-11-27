import time
from datetime import datetime
from functools import cache
from typing import Any

from rich.segment import Segment
from rich.style import Style
from textual.events import Click
from textual.strip import Strip
from textual.widget import Widget

from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import CAPTIONS
from jarvis.ui.die_plate import HOLDING, LISTENING, THINKING, DiePlate
from jarvis.ui.die_stage import LIT
from jarvis.ui.palette import BG, BRASS, INK_DIM, INK_FAINT, STEEL, WARM

type Caption = tuple[str, str, str]


class DieCaptions(Widget):
    """One margin of captions, each wired to its block's leader by a right-angle trace.

    A caption is the block's name and, on the right, a state word from `caption_text`, with one
    short dim line under them, cut with an ellipsis at the margin's width; the selected
    function's name is bold. A caption appears once its block is lit and draws in faint
    ink while the block's systems are down. Clicking a caption opens its function on the plate.
    """

    DEFAULT_CSS = f"DieCaptions {{ width: 36; height: 1fr; background: {BG}; }}"

    def __init__(self, side: str, plate: DiePlate, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._side = side
        self._plate = plate
        self._blocks: dict[int, str] = {}
        self._shown = ""
        self._strips: list[Strip] = []

    def redraw(self) -> None:
        """Redraws the margin when its captions, the selection or the size changed."""
        content = caption_text(self._plate.state, time.monotonic())
        shown = repr((content, self._plate.look, self._plate.selected, self._plate.size, self.size))
        if shown != self._shown and self._plate.size:
            self._shown = shown
            self._strips = self._draw(content)
            self.refresh()

    def render_line(self, y: int) -> Strip:
        """Returns row `y` of the margin as last drawn."""
        if not self._strips or len(self._strips) != self.size.height:
            self.redraw()
        return self._strips[y] if y < len(self._strips) else Strip.blank(self.size.width)

    def _draw(self, content: dict[str, Caption]) -> list[Strip]:
        geometry = self._plate.geometry()
        levels, dark = self._plate.look
        functions = [f for f in CAPTIONS if f in geometry.anchor and geometry.side[f] == self._side]
        functions.sort(key=lambda f: geometry.anchor[f][1])
        height, width = self.size.height, self.size.width
        grid = [[(" ", INK_DIM)] * width for _ in range(height)]
        gutter = width - 2 if self._side == "left" else 1
        left = 0 if self._side == "left" else 4
        room = width - 5
        place, cursor = {}, 0
        for function in functions:
            place[function] = max(geometry.anchor[function][1], cursor)
            cursor = place[function] + 2 + content[function][2].count("\n") + 1
        over = cursor - 1 - height
        bold: set[int] = set()
        self._blocks = {}
        for function in functions:
            if levels[function] < LIT:
                continue
            anchor, row = geometry.anchor[function][1], place[function] - max(0, over)
            heading = CAPTIONS[function]
            word, color, line = content[function]
            faint = function in dark
            ink = INK_FAINT if faint else INK_DIM
            self._trace(grid, anchor, row, gutter, width, ink)
            _put(grid, row, left, heading, INK_FAINT if faint else WARM)
            _put(grid, row, left + max(len(heading) + 1, room - len(word)), word,
                 INK_FAINT if faint else color)
            if function == self._plate.selected:
                bold.add(row)
            self._blocks[row] = function
            for k, text in enumerate(line.split("\n"), start=1):
                if len(text) > room - 2:
                    text = text[: room - 3] + "…"
                _put(grid, row + k, left + 2, text, INK_FAINT if faint else INK_DIM)
                self._blocks[row + k] = function
        strips = []
        for r, cells in enumerate(grid):
            segments = [Segment(char, _style(color, r in bold)) for char, color in cells]
            strips.append(Strip(Segment.simplify(segments), width))
        return strips

    def on_click(self, event: Click) -> None:
        """Opens the function of the clicked caption."""
        function = self._blocks.get(event.y)
        if function is not None:
            self._plate.open(function)

    def _trace(
        self, grid: list[list[tuple[str, str]]], a: int, b: int, g: int, width: int, ink: str
    ) -> None:
        if self._side == "left":
            if a == b:
                for k in range(g - 1, width):
                    _put(grid, a, k, "┄", ink)
                return
            for k in range(g + 1, width):
                _put(grid, a, k, "─", ink)
            _put(grid, a, g, "╰" if b < a else "╭", ink)
            _put(grid, b, g, "╮" if b < a else "╯", ink)
            _put(grid, b, g - 1, "─", ink)
        else:
            if a == b:
                for k in range(0, g + 2):
                    _put(grid, a, k, "┄", ink)
                return
            _put(grid, a, 0, "─", ink)
            _put(grid, a, g, "╯" if b < a else "╮", ink)
            _put(grid, b, g, "╭" if b < a else "╰", ink)
            _put(grid, b, g + 1, "─", ink)
        for r in range(min(a, b) + 1, max(a, b)):
            _put(grid, r, g, "│", ink)


def caption_text(state: BrainState, now: float) -> dict[str, Caption]:
    """Returns the state word, its colour and one short line of every function's caption.

    Args:
        state: The brain state.
        now: The monotonic time of the draw.
    """
    return {
        "responder": _responder(state),
        "hands": _hands(state),
        "memory": ("idle", INK_DIM, "turn log"),
        "self": ("idle", INK_DIM, "constitution sealed"),
        "ear": _ear(state),
        "voice": _voice(state),
        "sleep": ("saving", BRASS, "closing") if state.closing else ("idle", INK_DIM, "awake"),
    }


def _responder(state: BrainState) -> Caption:
    word, color = ("thinking", BRASS) if _thinking(state) else ("idle", INK_DIM)
    latency = f" · audio {state.latency_ms / 1000:.1f} s" if state.latency_ms is not None else ""
    return word, color, f"turn {state.turns}{latency}"


def _thinking(state: BrainState) -> bool:
    """Returns whether a reply runs: a replying state, or a pause that holds a provisional turn."""
    return state.turn_state in THINKING or (
        bool(state.provisional) and state.turn_state == "user_paused"
    )


def _hands(state: BrainState) -> Caption:
    cores = "\n".join(state.lit_titles)
    parts = []
    if state.working_count:
        parts.append(f"working {state.working_count}" if state.working_count > 1 else "working")
    if state.asking:
        parts.append(f"asks {len(state.asking)}")
    word = " · ".join(parts)
    if state.tool_running:
        return word, BRASS, f"a tool runs\n{cores}" if cores else "a tool runs"
    if cores:
        return word, BRASS, cores
    return "idle", INK_DIM, "tools ready"


def _ear(state: BrainState) -> Caption:
    if state.user_muted:
        return "muted", INK_DIM, "microphone muted"
    if state.connection_trouble:
        return "trouble", WARM, "connection lost"
    if state.turn_state == LISTENING or state.turn_state in HOLDING:
        return "listening", WARM, "end-of-turn ready"
    if state.heard:
        return "idle", INK_DIM, "microphone live"
    return "idle", INK_DIM, "microphone off"


def _voice(state: BrainState) -> Caption:
    if state.playing:
        return "speaking", STEEL, "audio playing"
    if _thinking(state):
        return "thinking", BRASS, "reply running"
    return "idle", INK_DIM, f"last spoke {_clock(state.spoke_ts)}"


def _clock(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M") if ts is not None else "—"


@cache
def _style(color: str, bold: bool) -> Style:
    return Style(color=color, bgcolor=BG, bold=bold)


def _put(grid: list[list[tuple[str, str]]], row: int, x: int, text: str, color: str) -> None:
    if 0 <= row < len(grid):
        cells = grid[row]
        for i, char in enumerate(text):
            if 0 <= x + i < len(cells):
                cells[x + i] = (char, color)
