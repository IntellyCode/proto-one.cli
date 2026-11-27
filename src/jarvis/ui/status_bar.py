from typing import Any

from rich.text import Text
from textual.widgets import Static

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, INK_DIM, INK_FAINT, WARM
from jarvis.ui.status_line import WORD_ANIMATED, WORD_LOOK, loading, slots
from jarvis.ui.status_marks import pulse

MARGIN = 6
WIDE = 160
MEDIUM = 120


def margin_for(width: int) -> int:
    """Returns the side margin for a window `width` cells wide: 6 from 160, 3 from 120, else 1."""
    return MARGIN if width >= WIDE else 3 if width >= MEDIUM else 1
SEPARATOR = " · "
MUTED_MARK = "⠒⠒⠒ "


class StatusBar(Static):
    """The state row of the header, shown on every page.

    The left side holds three slots joined by ` · `. Slot 1 is the audio channel: `listening` while
    the owner speaks or pauses, `speaking` while audio plays, `typing` while a reply is written,
    `closing` during shutdown, `transcribing` while transcription mode is on and `quiet` otherwise,
    a muted microphone included. Slot 2 reads `thinking` while System 1 generates and no audio
    plays. Slot 3 reads `working` while a tool runs or an agent runs without an open question,
    with the count of those agents plus a running tool after it when above one (`working 2`); a
    fourth word reads `asks N` while N agents wait for an answer. Three empty slots read `idle`
    unless the microphone is muted, and slots 1 and 2 stay empty while the mind or the
    microphone loads. The
    right side carries the muted indicator, drawn in the faint engraving and the dim bold name of
    the muted audio ADC, which reads `TRANSCRIBING` while transcription mode is on, the `TROUBLE`
    flag and the detail of every failed system. The mark of `thinking`, `working` and `closing`
    pulses in brass. `show` redraws the bar from the `BrainState` it was built with and changes
    the widget only when the text changed.
    """

    DEFAULT_CSS = f"""
    StatusBar {{ height: 1; margin: 1 0; padding: 0 {MARGIN}; background: {BG}; }}
    """

    def __init__(self, state: BrainState, **kwargs: Any) -> None:
        super().__init__("", **kwargs)
        self._state = state
        self.word = "idle"
        self._shown: tuple[str, tuple[tuple[int, int, str], ...]] | None = None
        self._notice = ("", 0.0)

    def notify(self, word: str, until: float) -> None:
        """Shows the dim `word` at the right of the bar until the monotonic time `until`."""
        self._notice = (word, until)

    def show(self, now: float) -> None:
        """Redraws the bar for the monotonic time `now`."""
        state = self._state
        working = state.working_count > 0
        counted = state.working_count > 1
        words = ("", "", "working" if working else "")
        if not loading(state.systems):
            words = slots(
                state.turn_state,
                state.playing,
                muted=state.user_muted,
                hearing=state.speech_active,
                closing=state.closing,
                typing=state.typing,
                generating=state.generating,
                working=working,
                transcribing=state.transcribing,
            )
        words = tuple(w for w in words if not (w == "idle" and state.asking))
        words = (*words, "asks" if state.asking else "")
        labels = {
            "working": f"working {state.working_count}" if counted else "working",
            "asks": f"asks {len(state.asking)}",
        }
        self.word = SEPARATOR.join(labels.get(word, word) for word in words if word)
        text = Text()
        for word in filter(None, words):
            glyph, style = WORD_LOOK[word]
            if word in WORD_ANIMATED:
                style = pulse(now)
            if text:
                text.append(SEPARATOR, style=INK_DIM)
            text.append(f"{glyph} ", style=style)
            text.append(labels.get(word, word), style=f"bold {style}")
        right = Text()
        if state.user_muted or state.transcribing:
            right.append(MUTED_MARK, style=INK_FAINT)
            right.append(
                "TRANSCRIBING" if state.transcribing else "MUTED", style=f"bold {INK_DIM}"
            )
        if state.connection_trouble:
            right.append("   " * bool(right) + "TROUBLE", style=f"bold {WARM}")
        for system in state.systems.values():
            if system.status == "failed":
                right.append("   " * bool(right) + str(system.detail), style=f"bold {WARM}")
        if now < self._notice[1]:
            right.append("   " * bool(right) + self._notice[0], style=INK_DIM)
        text.append(" " * max(2, self.content_size.width - len(text) - len(right)))
        text.append_text(right)
        spans = tuple((span.start, span.end, str(span.style)) for span in text.spans)
        shown = (text.plain, spans)
        if shown != self._shown:
            self._shown = shown
            self.update(text, layout=False)
