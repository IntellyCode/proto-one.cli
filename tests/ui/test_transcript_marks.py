import asyncio

from rich.text import Text
from textual.content import Content
from textual.widgets import Static

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    Correction,
    PartialTranscript,
    TurnRecorded,
    TurnStateChanged,
    TurnView,
)
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.palette import BRASS
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import TS, TURN_RECORD

CONFIG = UiConfig(
    show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto"
)
SIZE = (130, 42)
CORRECTION = Correction(
    raw_span="Jervis",
    term="Jarvis",
    term_id="L-Jarvis",
    alias_id=None,
    method="fuzzy",
    cost=0.1,
    start_ts=TS,
    end_ts=TS + 0.5,
    start=4,
    end=10,
)
IDLE = TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def sources() -> UiSources:
    """Returns fixed pull values for the app."""
    return UiSources(
        turn=lambda: IDLE,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
        feed=lambda task_id: [],
        feed_size=500,
    )


def _brass(style: object) -> bool:
    color = getattr(style, "foreground", None)
    if color is not None and hasattr(color, "hex"):
        return color.hex.upper() == BRASS.upper()
    return BRASS in str(style)


def marked(text: Text | Content) -> list[str]:
    """Returns the pieces of `text` that draw in the brass correction style."""
    return [text.plain[span.start : span.end] for span in text.spans if _brass(span.style)]


async def test_the_live_line_marks_corrected_words():
    bus = EventBus(asyncio.get_running_loop())
    app = JarvisTui(bus, CONFIG, sources(), "truecolor")
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        bus.publish(TurnStateChanged(ts=TS, old="idle", new="user_speaking"))
        bus.publish(
            PartialTranscript(
                ts=TS,
                utterance_id="U-1",
                text="ask Jarvis now",
                raw_text="ask Jervis now",
                words=[],
                corrections=[CORRECTION],
            )
        )
        await pilot.pause()
        live = app.query_one("#live", Static).render()
    assert isinstance(live, Text | Content)
    assert live.plain == "You         ask Jarvis now"
    assert marked(live) == ["Jarvis"]


async def test_the_transcript_marks_a_corrected_voice_user_turn():
    bus = EventBus(asyncio.get_running_loop())
    app = JarvisTui(bus, CONFIG, sources(), "truecolor")
    record = TURN_RECORD.model_copy(
        update={
            "speaker": "user",
            "channel": "voice",
            "text": "ask Jarvis now",
            "corrections": [CORRECTION],
        }
    )
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        bus.publish(TurnRecorded(ts=TS, record=record))
        await pilot.pause()
        await pilot.press("ctrl+t")
        async with asyncio.timeout(5.0):
            while not app.transcript.lines:
                await pilot.pause()
        strips = list(app.transcript.lines)
    segments = [segment for strip in strips for segment in strip._segments]
    assert "".join(segment.text for segment in segments).split() == ["You", "ask", "Jarvis", "now"]
    assert any(
        "Jarvis" in segment.text and BRASS in str(segment.style) for segment in segments
    )
