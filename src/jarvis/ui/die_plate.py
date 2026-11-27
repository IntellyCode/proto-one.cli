import math
import time
from collections.abc import Callable
from typing import Any

from rich.segment import Segment
from rich.style import Style
from textual.binding import Binding
from textual.events import Click
from textual.geometry import Region
from textual.message import Message
from textual.strip import Strip
from textual.timer import Timer
from textual.widget import Widget

from jarvis.contracts.literals import SPEAKING_STATES as THINKING
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_geometry import BITS, PRIORITY, DieGeometry, Interior
from jarvis.ui.die_part import PARTS, DiePart
from jarvis.ui.die_stage import ENCLOSURE, LIT, Stages, stages, staging
from jarvis.ui.palette import BG, BRASS, BRASS_HI, INK, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.status_line import HOLDING_STATES as HOLDING

LISTENING = "user_speaking"
LANE_COLORS = {"answer_speaking": STEEL, "interjecting": STEEL}
PULSE_S = 0.6
BREATH_S = 4.0
VOICE_BAND = 3
STYLES = {color: Style(color=color, bgcolor=BG) for color in PRIORITY}
BLANK = Style(bgcolor=BG)
LABEL = Style(color=WARM, bgcolor=BG, bold=True)
LABEL_SELECTED = Style(color=BG, bgcolor=WARM, bold=True)
LABEL_MUTED = Style(color=INK_DIM, bgcolor=BG, bold=True)
LABEL_FAINT = Style(color=INK_FAINT, bgcolor=BG, bold=True)
MUTED = "MUTED"
MOVES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}

type Put = Callable[[int, int, str], None]


class DiePlate(Widget, can_focus=True):
    """The system-on-chip die drawn in braille, each block a click target for its function.

    The engraving is rasterised once per size; one frame timer at `fps` draws the overlays of
    the active functions and refreshes the rows they touch. Events only change the state and
    call `wake`; the timer pauses itself once nothing animates or while the plate is hidden.
    While the owner speaks the audio ADC draws his level as a waveform and while the floor is held
    a drifting stipple; while the owner has muted the microphone it is drawn faint, named `MUTED`
    and carries no overlay; while Jarvis
    speaks the audio DAC carries moving bands, brass on the bridge lane and steel on the answer
    lane; the performance cores hatch from commit to the end of the answer, the GPU hatches per
    running tool and lights the tile of each running agent's core number (Core 1 the first tile,
    Core 2 the second, ...), the power manager breathes on a `BREATH_S` cycle while Jarvis
    closes, and a pulse runs along the leader of a function an event enters. The audio DAC
    carries its bands while audio reaches the device. The stages of `stages` set what each block
    shows: nothing,
    its name in grey, its name and enclosure in faint ink, or everything lit; a block whose
    systems are down draws in faint ink and carries no overlay. The die outline appears with the
    first enclosure.

    Arrow keys move the selection to the nearest block in that direction and Enter opens it.
    """

    BINDINGS = [
        *[Binding(key, f"move('{key}')", show=False) for key in MOVES],
        Binding("enter", "open", show=False),
    ]
    DEFAULT_CSS = f"DiePlate {{ background: {BG}; width: 1fr; height: 1fr; }}"

    class Selected(Message):
        """Posted when the selection moves to `function`."""

        def __init__(self, function: str) -> None:
            super().__init__()
            self.function = function

    class Opened(Message):
        """Posted when the block of `function` is clicked or opened with Enter."""

        def __init__(self, function: str) -> None:
            super().__init__()
            self.function = function

    def __init__(self, state: BrainState, fps: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.state = state
        self.selected = "responder"
        self._fps = fps
        self._geometry: DieGeometry | None = None
        self._overlay: dict[tuple[int, int], tuple[int, str]] = {}
        self._overlay_rows: set[int] = set()
        self._static: dict[int, Strip] = {}
        self._leader_fn: dict[tuple[int, int], str] = {}
        self._look: Stages | None = None
        self._active: frozenset[str] = frozenset()
        self._timer: Timer | None = None

    @property
    def look(self) -> Stages:
        """The stage of every function and the dark functions, as last drawn."""
        if self._look is None:
            self._look = stages(self.state, {part.function for part in PARTS}, time.monotonic())
        return self._look

    def on_mount(self) -> None:
        """Creates the paused frame timer."""
        self._timer = self.set_interval(1 / self._fps, self._tick, pause=True)

    def wake(self) -> None:
        """Resumes the frame timer."""
        if self._timer is not None:
            self._timer.resume()

    def geometry(self) -> DieGeometry:
        """Returns the rasterised floorplan for the current size."""
        size = (self.size.width, self.size.height)
        if self._geometry is None or (self._geometry.cols, self._geometry.rows) != size:
            self._geometry = DieGeometry(*size)
            self._leader_fn = {
                (self._geometry.anchor[function][1], col): function
                for function, cols in self._geometry.leaders.items()
                for col in cols
            }
            self._overlay = {}
            self._overlay_rows = set()
            self._static = {}
        return self._geometry

    def select(self, function: str) -> None:
        """Moves the selection to `function`."""
        self.selected = function
        self._static = {}
        self.refresh()
        self.post_message(self.Selected(function))

    def open(self, function: str) -> None:
        """Selects `function` and posts `Opened`."""
        self.select(function)
        self.post_message(self.Opened(function))

    def action_move(self, key: str) -> None:
        """Selects the nearest block in the direction of arrow `key`."""
        dx, dy = MOVES[key]
        col, row = self.geometry().anchor[self.selected]
        best: tuple[float, str] | None = None
        for function, (c, r) in self.geometry().anchor.items():
            along = (c - col) * dx + (r - row) * 2 * dy
            across = abs((c - col) * dy) + abs((r - row) * 2 * dx)
            if function != self.selected and along > 0:
                score = along + 2 * across
                if best is None or score < best[0]:
                    best = (score, function)
        if best is not None:
            self.select(best[1])

    def action_open(self) -> None:
        """Opens the selected block."""
        self.open(self.selected)

    def on_click(self, event: Click) -> None:
        """Opens the block under the click."""
        geometry = self.geometry()
        if 0 <= event.y < geometry.rows and 0 <= event.x < geometry.cols:
            function = geometry.cell_fn[event.y][event.x]
            if function is not None:
                self.open(function)

    def render_line(self, y: int) -> Strip:
        """Returns row `y`: the engraving, the overlays over it and the block names.

        A row without overlay comes from a cache kept per size and selection.
        """
        geometry = self.geometry()
        if y not in self._overlay_rows:
            if y not in self._static:
                self._static[y] = self._strip(geometry, y)
            return self._static[y]
        return self._strip(geometry, y)

    def restyle(self) -> None:
        """Redraws the engraving for the current state and wakes the frame timer."""
        self._look = None
        self._static = {}
        self.refresh()
        self.wake()

    def _active_functions(self) -> frozenset[str]:
        state = self.state
        active = set()
        if state.tool_running or state.lit_cores:
            active.add("hands")
        if state.turn_state in THINKING:
            active.add("responder")
        if state.playing:
            active.add("voice")
        if not state.user_muted and (state.turn_state == LISTENING or state.speech_active):
            active.add("ear")
        if state.closing:
            active.add("sleep")
        return frozenset(active)

    def _frame_style(self, function: str, level: int, dark: frozenset[str]) -> Style:
        if function in dark or level < LIT or (function == "ear" and self.state.user_muted):
            return STYLES[INK_FAINT]
        if function == self.selected or function in self._active:
            return STYLES[BRASS]
        return STYLES[INK_DIM]

    def _label_style(self, function: str, level: int, dark: frozenset[str]) -> Style:
        if function in dark or (function == "ear" and self.state.user_muted):
            return LABEL_FAINT
        if level < LIT:
            return LABEL_MUTED
        return LABEL_SELECTED if function == self.selected else LABEL

    def _strip(self, geometry: DieGeometry, y: int) -> Strip:
        levels, dark = self.look
        labels = geometry.labels.get(y, {})
        bits_row, colors_row = geometry.bits[y], geometry.colors[y]
        muted = self.state.user_muted
        outline = max(levels.values()) >= ENCLOSURE
        ear_col, ear_row = geometry.anchor["ear"]
        start = ear_col - len(MUTED) // 2
        muted_label = dict(enumerate(MUTED, start)) if muted and y == ear_row else {}
        segments: list[Segment] = []
        for col in range(geometry.cols):
            block = geometry.cell_fn[y][col]
            owner = block or self._leader_fn.get((y, col))
            level = levels[owner] if owner else 0
            ear = muted and block == "ear"
            if ear and col in muted_label and level >= LIT:
                segments.append(Segment(muted_label[col], LABEL_MUTED))
                continue
            label = labels.get(col)
            frame = geometry.frames.get((y, col))
            if frame is not None and frame[1] < 0:
                lit = min(levels.values()) >= LIT
                shown = outline and not geometry.labels.get(y, {}).get(col)
                style = STYLES[INK_DIM if lit else INK_FAINT]
                segments.append(Segment(frame[0], style) if shown else Segment(" ", BLANK))
                continue
            if frame is not None and label is None:
                function = PARTS[frame[1]].function
                if levels[function] >= ENCLOSURE:
                    char = frame[0]
                    style = self._frame_style(function, levels[function], dark)
                    segments.append(Segment(char, style))
                else:
                    segments.append(Segment(" ", BLANK))
                continue
            if label is not None:
                char, i = label
                function = PARTS[i].function
                if levels[function]:
                    style = self._label_style(function, levels[function], dark)
                    segments.append(Segment(char, style))
                else:
                    segments.append(Segment(" ", BLANK))
                continue
            bits, color = bits_row[col], colors_row[col]
            if owner is None:
                shown = outline and bits
                color = color if min(levels.values()) >= LIT else INK_FAINT
            elif level < LIT:
                shown = level >= ENCLOSURE and block is not None and bits
                color = INK_FAINT
            elif owner in dark or ear:
                shown = bits
                color = INK_FAINT
            else:
                shown = True
                overlay = self._overlay.get((y, col))
                if overlay is not None:
                    bits = overlay[0] | (bits if color == INK else 0)
                    color = overlay[1]
            if shown and bits:
                segments.append(Segment(chr(0x2800 + bits), STYLES[color]))
            else:
                segments.append(Segment(" ", BLANK))
        return Strip(Segment.simplify(segments), geometry.cols)

    def _tick(self) -> None:
        if not self.size and self._timer is not None:
            self._timer.pause()
            return
        now = time.monotonic()
        geometry = self.geometry()
        look = stages(self.state, {part.function for part in PARTS}, now)
        active = self._active_functions()
        if look != self._look or active != self._active:
            self._look = look
            self._active = active
            self._static = {}
            self.refresh()
        old = self._overlay_rows
        self._overlay = self._draw(geometry, now)
        self._overlay_rows = {row for row, _ in self._overlay}
        if not self._animating(now) and self._timer is not None:
            self._timer.pause()
        rows = sorted(old | self._overlay_rows)
        runs: list[Region] = []
        for row in rows:
            if runs and runs[-1].bottom == row:
                runs[-1] = Region(0, runs[-1].y, geometry.cols, runs[-1].height + 1)
            else:
                runs.append(Region(0, row, geometry.cols, 1))
        if runs:
            self.refresh(*runs)

    def _animating(self, now: float) -> bool:
        state = self.state
        return (
            state.closing
            or staging(state, now)
            or state.playing
            or state.turn_state != "idle"
            or state.tool_running
            or bool(state.running_agents)
            or any(now - ts < PULSE_S for ts in state.pulses.values())
        )

    def _draw(self, geometry: DieGeometry, now: float) -> dict[tuple[int, int], tuple[int, str]]:
        out: dict[tuple[int, int], tuple[int, str]] = {}

        def put(sx: int, sy: int, color: str) -> None:
            key = (sy // 4, sx // 2)
            bits, old = out.get(key, (0, color))
            if PRIORITY[old] < PRIORITY[color]:
                color = old
            out[key] = (bits | BITS[sy % 4][sx % 2], color)

        state = self.state
        for i, part in enumerate(PARTS):
            interior = geometry.interior[i]
            match part.function:
                case "ear" if state.user_muted:
                    pass
                case "ear" if state.turn_state == LISTENING:
                    _waveform(part.rect, interior, state.wave, put)
                case "ear" if state.turn_state in HOLDING:
                    _stipple(interior, int(now * 2), put)
                case "voice" if state.playing:
                    color = LANE_COLORS.get(state.turn_state, STEEL)
                    _bands(interior, int(now * 10), color, put)
                case "responder" if state.turn_state in THINKING:
                    _hatch(interior, int(now * 6), 5, -1, put)
                case "hands":
                    if state.tool_running:
                        _hatch(interior, int(now * 4), 5, 1, put)
                    _cores(part, interior, state.lit_cores, int(now * 3), put)
                case "sleep" if state.closing:
                    _breath(interior, 0.5 + 0.5 * math.sin(now * 2 * math.pi / BREATH_S), put)
        for function, ts in state.pulses.items():
            if now - ts < PULSE_S and function in geometry.anchor:
                _leader_pulse(geometry, function, (now - ts) / PULSE_S, put)
        return out


def _waveform(rect: tuple[float, float, float, float], interior: Interior, wave: list[float],
              put: Put) -> None:
    x0, y0, x1, y1 = rect
    middle, half, n = (y0 + y1) / 2, (y1 - y0) / 2, len(wave)
    for sx, sy, x, y in interior:
        index = int((x - x0) / (x1 - x0) * n)
        if sx % 2 == 0 and 0 <= index < n and abs(y - middle) < wave[index] * half:
            put(sx, sy, WARM)


def _stipple(interior: Interior, phase: int, put: Put) -> None:
    for sx, sy, _, _ in interior:
        if (sx * 7 + sy * 13 + phase) % 11 == 0:
            put(sx, sy, WARM)


def _bands(interior: Interior, phase: int, color: str, put: Put) -> None:
    for sx, sy, _, _ in interior:
        if sy % 2 == 0 and (sx + phase) % 8 < VOICE_BAND:
            put(sx, sy, color)


def _hatch(interior: Interior, phase: int, step: int, slope: int, put: Put) -> None:
    for sx, sy, _, _ in interior:
        if (sx + slope * sy + phase) % step == 0:
            put(sx, sy, BRASS)


def _cores(part: DiePart, interior: Interior, lit: list[int], phase: int, put: Put) -> None:
    columns, rows = part.tiles or (1, 1)
    x0, y0, x1, y1 = part.rect
    for sx, sy, x, y in interior:
        column = int((x - x0) / (x1 - x0) * columns)
        row = int((y - y0) / (y1 - y0) * rows)
        if row * columns + column + 1 in lit and (sx + sy) % 3 != 2:
            put(sx, sy, BRASS_HI if phase // 3 % 2 else BRASS)


def _breath(interior: Interior, depth: float, put: Put) -> None:
    for sx, sy, _, _ in interior:
        if sy % 4 == 0 and (sx * 31 + sy * 7) % 10 < 3 + 5 * depth:
            put(sx, sy, BRASS)


def _leader_pulse(geometry: DieGeometry, function: str, progress: float, put: Put) -> None:
    cells = geometry.leaders[function]
    if not cells:
        return
    _, row = geometry.anchor[function]
    head = cells[-1] + (cells[0] - cells[-1]) * progress
    for col in cells:
        if abs(col - head) < 2:
            put(col * 2, row * 4 + 1, BRASS)
            put(col * 2 + 1, row * 4 + 1, BRASS)
