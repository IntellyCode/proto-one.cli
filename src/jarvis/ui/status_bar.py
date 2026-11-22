from typing import Any

from rich.text import Text
from textual.widgets import Static

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, BRASS, INK_DIM, INK_FAINT, STEEL, WARM
from jarvis.ui.status_line import ANIMATED, SPINNER, phase

MARGIN = 4
LOOKS = {
    "LOADING": ("", "", INK_DIM),
    "LISTENING": ("idle", "○", INK_DIM),
    "MUTED": ("idle", "○", INK_DIM),
    "HEARING": ("listening", "●", WARM),
    "HOLDING": ("listening", "●", WARM),
    "THINKING": ("thinking", "⠋", BRASS),
    "SPEAKING": ("speaking", "▶", STEEL),
    "TYPING": ("typing", "▶", STEEL),
    "CLOSING": ("closing", "⠋", BRASS),
}
WORKING = "◆ working"
MUTED_MARK = "⠒⠒⠒ "
STATE_GAP = 6


class StatusBar(Static):
    """The state row of the header, shown on every page.

    The left side names the state: `listening` while the owner speaks or pauses, `thinking` while
    the reply runs without audio, `speaking` while audio plays, `typing` while a reply is
    written, `idle` in every other state and `closing` during shutdown. `working` follows the
    state while a worker task is queued or running. The right side carries the muted indicator,
    drawn in the faint engraving and the dim bold name of the muted audio ADC, the `OFF RECORD`
    and `READING PAUSED` flags, the `TROUBLE` flag and the detail of a failed `microphone`
    system. The glyph of `thinking` and `closing` spins. `show` redraws the bar from the
    `BrainState` it was built with and changes the widget only when the text changed.
    """

    DEFAULT_CSS = f"""
    StatusBar {{ height: 1; margin: 1 0; padding: 0 {MARGIN}; background: {BG}; }}
    """

    def __init__(self, state: BrainState, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._state = state
        self.word = "idle"
        self._shown: tuple[str, tuple[tuple[int, int, str], ...]] | None = None

    def show(self, now: float) -> None:
        """Redraws the bar for the monotonic time `now`."""
        state = self._state
        key = phase(
            state.turn_state,
            state.playing,
            state.systems,
            muted=state.user_muted,
            hearing=state.speech_active,
            closing=state.closing,
            typing=state.typing,
            provisional=bool(state.provisional),
        )
        self.word, glyph, style = LOOKS[key]
        if key in ANIMATED:
            glyph = SPINNER[int(now * 10) % len(SPINNER)]
        text = Text()
        if self.word:
            text.append(f"{glyph} {self.word}", style=f"bold {style}")
        if any(task.status in ("queued", "running") for task in state.workers.values()):
            text.append(" " * STATE_GAP + WORKING, style=f"bold {BRASS}")
        right = Text()
        if state.user_muted:
            right.append(MUTED_MARK, style=INK_FAINT)
            right.append("MUTED", style=f"bold {INK_DIM}")
        if state.off_record:
            right.append("   " * bool(right) + "OFF RECORD", style=f"bold {WARM}")
        if state.reading_paused:
            right.append("   " * bool(right) + "READING PAUSED", style=f"bold {INK_DIM}")
        if state.connection_trouble:
            right.append("   " * bool(right) + "TROUBLE", style=f"bold {WARM}")
        microphone = state.systems.get("microphone")
        if microphone is not None and microphone.status == "failed":
            right.append("   " * bool(right) + str(microphone.detail), style=f"bold {WARM}")
        text.append(" " * max(2, self.content_size.width - len(text) - len(right)))
        text.append_text(right)
        spans = tuple((span.start, span.end, str(span.style)) for span in text.spans)
        shown = (text.plain, spans)
        if shown != self._shown:
            self._shown = shown
            self.update(text, layout=False)
