import asyncio

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    Correction,
    TurnRecorded,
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
