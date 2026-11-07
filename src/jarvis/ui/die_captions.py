import time
from collections.abc import Callable
from datetime import datetime
from functools import cache

from rich.segment import Segment
from rich.style import Style
from textual.events import Click
from textual.strip import Strip
from textual.widget import Widget

from jarvis.contracts import TurnView
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import CAPTIONS
from jarvis.ui.die_plate import HOLDING, LANE_COLORS, LISTENING, RECALL_S, THINKING, DiePlate
from jarvis.ui.palette import BG, BRASS, INK_DIM, STEEL, WARM

QUOTE = 19

type Caption = tuple[str, str, list[str]]


class DieCaptions(Widget):
    """One margin of captions, each wired to its block's leader by a right-angle trace.

    A caption carries the block's name as heading, a state word on the right and two lines of
    live data from `caption_text`; the selected function's heading is bold. Clicking a caption
    opens its function on the plate.
    """

    DEFAULT_CSS = f"DieCaptions {{ width: 36; height: 1fr; background: {BG}; }}"

    def __init__(self, side: str, plate: DiePlate, turn: Callable[[], TurnView], **kwargs):
        super().__init__(**kwargs)
        self._side = side
        self._plate = plate
        self._turn = turn
        self._blocks: dict[int, str] = {}
        self._shown = ""
        self._strips: list[Strip] = []

    def redraw(self):
        """Redraws the margin when its captions, the selection or the size changed."""
        content = caption_text(self._plate.state, self._turn(), time.monotonic())
        shown = repr((content, self._plate.selected, self._plate.size, self.size))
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
        functions = [f for f in CAPTIONS if f in geometry.anchor and geometry.side[f] == self._side]
        functions.sort(key=lambda f: geometry.anchor[f][1])
        height, width = self.size.height, self.size.width
        grid = [[(" ", INK_DIM)] * width for _ in range(height)]
        place, cursor = {}, 0
        for function in functions:
            place[function] = max(geometry.anchor[function][1], cursor)
            cursor = place[function] + 4
        over = cursor - 1 - height
        for function in functions:
            place[function] -= max(0, over)
        gutter = width - 2 if self._side == "left" else 1
        left = 1 if self._side == "left" else 4
        room = width - 5
        bold: set[int] = set()
        self._blocks = {}
        for function in functions:
            anchor, row = geometry.anchor[function][1], place[function]
            heading = CAPTIONS[function]
            word, color, lines = content[function]
            self._trace(grid, anchor, row, gutter, width)
            _put(grid, row, left, heading, WARM)
            _put(grid, row, left + max(len(heading) + 1, room - len(word)), word, color)
            for k, line in enumerate(lines[:2]):
                _put(grid, row + 1 + k, left + 2, line[: room - 2], INK_DIM)
            if function == self._plate.selected:
                bold.add(row)
            for r in range(row, row + 3):
                self._blocks[r] = function
        strips = []
        for r, cells in enumerate(grid):
            segments = [Segment(char, _style(color, r in bold)) for char, color in cells]
            strips.append(Strip(Segment.simplify(segments), width))
        return strips

    def on_click(self, event: Click):
        """Opens the function of the clicked caption."""
        function = self._blocks.get(event.y)
        if function is not None:
            self._plate.open(function)

    def _trace(self, grid: list[list[tuple[str, str]]], a: int, b: int, g: int, width: int):
        if self._side == "left":
            if a == b:
                for k in range(g - 1, width):
                    _put(grid, a, k, "┄", INK_DIM)
                return
            for k in range(g + 1, width):
                _put(grid, a, k, "─", INK_DIM)
            _put(grid, a, g, "╰" if b < a else "╭", INK_DIM)
            _put(grid, b, g, "╮" if b < a else "╯", INK_DIM)
            _put(grid, b, g - 1, "─", INK_DIM)
        else:
            if a == b:
                for k in range(0, g + 2):
                    _put(grid, a, k, "┄", INK_DIM)
                return
            _put(grid, a, 0, "─", INK_DIM)
            _put(grid, a, g, "╯" if b < a else "╮", INK_DIM)
            _put(grid, b, g, "╭" if b < a else "╰", INK_DIM)
            _put(grid, b, g + 1, "─", INK_DIM)
        for r in range(min(a, b) + 1, max(a, b)):
            _put(grid, r, g, "│", INK_DIM)


def caption_text(state: BrainState, view: TurnView, now: float) -> dict[str, Caption]:
    """Returns the state word, its colour and two data lines of every function's caption.

    Args:
        state: The brain state.
        view: The turn controller's view, for the end-of-turn probability and hold.
        now: The monotonic time, against which a recall fades.
    """
    user = state.user_ts
    return {
        "responder": _responder(state),
        "hands": _hands(state),
        "memory": _memory(state, now),
        "self": ("steady", INK_DIM, ["self · constitution sealed", "appraises after each talk"]),
        "eye": ("closed", INK_DIM, ["eye · camera off this stage", f"last turn {_clock(user)}"]),
        "ear": _ear(state, view),
        "voice": _voice(state),
        "sleep": _sleep(state),
        "pulse": _pulse(state),
    }


def _responder(state: BrainState) -> Caption:
    word, color = ("composing", BRASS) if state.turn_state in THINKING else ("ready", INK_DIM)
    mode = f" · {state.end_mode}" if state.end_mode else ""
    latency = (
        f"last reply {state.latency_ms / 1000:.1f} s to first audio"
        if state.latency_ms is not None
        else "no reply timed yet"
    )
    return word, color, [f"responder · turn {state.turns}{mode}", latency]


def _hands(state: BrainState) -> Caption:
    active = [w for w in state.workers.values() if w.status in ("queued", "running")]
    if active:
        running = sum(w.status == "running" for w in active)
        word = f"{running} running" if running else f"{len(active)} queued"
        return word, BRASS, [f"workers · {w.effort} · {w.summary}" for w in active[:2]]
    done = [w for w in state.workers.values() if w.status == "done"]
    cost = sum(w.cost_usd or 0.0 for w in done)
    return "idle", INK_DIM, ["workers · none running", f"{len(done)} done · ${cost:.2f}"]


def _memory(state: BrainState, now: float) -> Caption:
    if not state.recalled:
        return "quiet", INK_DIM, ["memory · nothing recalled yet", _last_pass(state)]
    color = BRASS if now - state.recall_ts < RECALL_S else INK_DIM
    lines = [f"memory · injected into turn {state.turns}", " ".join(state.recalled)]
    return f"{len(state.recalled)} recalled", color, lines


def _ear(state: BrainState, view: TurnView) -> Caption:
    if state.user_muted:
        return "muted", INK_DIM, ["ear · microphone muted", "esc m listens again"]
    if state.turn_state == LISTENING or state.turn_state in HOLDING:
        word = "listening" if state.turn_state == LISTENING else "holding"
        heard = " ".join(state.partials.values())
        quote = heard if len(heard) <= QUOTE else "…" + heard[-QUOTE + 1 :]
        end = "end-of-turn ready"
        if view.p_end is not None:
            hold = f" · hold: {view.hold_reason}" if view.hold_reason else ""
            end = f"p_end {view.p_end:.2f}{hold}"
        return word, WARM, [f'ear · "{quote}"' if heard else "ear · hearing Denis", end]
    if state.muted:
        return "muted", INK_DIM, ["ear · muted while speaking", "empty Enter stops speech"]
    if state.heard:
        return "open", INK_DIM, ["ear · mic live, silence", "end-of-turn ready"]
    return "at rest", INK_DIM, ["ear · microphone off", "typed lines reach Jarvis"]


def _voice(state: BrainState) -> Caption:
    if state.turn_state in LANE_COLORS:
        word = state.turn_state.removesuffix("_speaking").replace("_", " ")
        word = f"{word} lane" if word in ("bridge", "answer") else word
        clause = state.clause or ""
        quote = clause if len(clause) <= QUOTE else clause[: QUOTE - 1] + "…"
        bridge = f'bridge: "{state.bridge_text}"' if state.bridge_text else ""
        return word, STEEL if word != "bridge lane" else BRASS, [f'voice · "{quote}"', bridge]
    return "quiet", INK_DIM, ["voice · ready", f"last spoke {_clock(state.spoke_ts)}"]


def _sleep(state: BrainState) -> Caption:
    if state.closing:
        done = state.passes[state.closing_from :]
        last = done[-1].summary if done else "conversation passes running"
        return "saving", BRASS, [f"closing · {len(done)} passes done", last]
    if not state.passes:
        return "waiting", INK_DIM, ["sleep · no pass this run", "passes follow each conversation"]
    last = state.passes[-1]
    return "waiting", INK_DIM, [f"{last.role} · {_clock(last.ts)}", last.summary]


def _pulse(state: BrainState) -> Caption:
    if not state.beats:
        return "waiting", INK_DIM, ["heartbeat · no tick this run", ""]
    last = state.beats[-1]
    color = BRASS if last.outcome == "finding" else INK_DIM
    return last.outcome, color, [f"heartbeat · last {_clock(last.ts)}", last.page or ""]


def _last_pass(state: BrainState) -> str:
    return f"last pass {_clock(state.passes[-1].ts)}" if state.passes else ""


@cache
def _style(color: str, bold: bool) -> Style:
    return Style(color=color, bgcolor=BG, bold=bold)


def _clock(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%H:%M") if ts is not None else "—"


def _put(grid: list[list[tuple[str, str]]], row: int, x: int, text: str, color: str):
    if 0 <= row < len(grid):
        cells = grid[row]
        for i, char in enumerate(text):
            if 0 <= x + i < len(cells):
                cells[x + i] = (char, color)
