import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    Correction,
    Event,
    PartialTranscript,
    StopRequested,
    TurnRecorded,
    TurnView,
    UserTextSubmitted,
)
from jarvis.ui import line_ui
from jarvis.ui.line_ui import LineUI
from tests.contracts.samples import TS, TURN_RECORD

CORRECTION = Correction(
    raw_span="Jervis",
    term="Jarvis",
    term_id="L-Jarvis",
    alias_id=None,
    method="fuzzy",
    cost=0.2,
    start_ts=TS,
    end_ts=TS + 0.5,
    start=4,
    end=10,
)

CONFIG = UiConfig(
    show_partials=True, status_line=True, mode="lines", fps=15, color_system="auto"
)


def view(state: str) -> TurnView:
    return TurnView(state=state, p_end=None, hold_reason=None, held_since_ts=None)


def partial(
    utterance_id: str, text: str, corrections: list[Correction] | None = None
) -> PartialTranscript:
    return PartialTranscript(
        ts=TS,
        utterance_id=utterance_id,
        text=text,
        raw_text=text,
        words=[],
        corrections=corrections or [],
    )


def final(text: str, corrections: list[Correction] | None = None) -> TurnRecorded:
    record = TURN_RECORD.model_copy(
        update={
            "speaker": "user",
            "channel": "voice",
            "text": text,
            "corrections": corrections or [],
        }
    )
    return TurnRecorded(ts=TS, record=record)


def message(ui: LineUI) -> str:
    return "".join(text for _, text in ui._message())


async def run_with(keys: str) -> list[Event]:
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(Event)
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        ui = LineUI(bus, CONFIG, lambda: "idle", lambda: view("idle"))
        run = asyncio.create_task(ui.run())
        pipe.send_text(keys)
        await asyncio.wait_for(run, 2.0)
    subscription.close()
    return [event async for event in subscription]


@asynccontextmanager
async def running(
    turn: Callable[[], TurnView], config: UiConfig = CONFIG
) -> AsyncIterator[tuple[EventBus, LineUI]]:
    bus = EventBus(asyncio.get_running_loop())
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        ui = LineUI(bus, config, lambda: "idle", turn)
        run = asyncio.create_task(ui.run())
        await asyncio.sleep(0)
        yield bus, ui
        pipe.send_text("\x04")
        await asyncio.wait_for(run, 2.0)


async def until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 2.0
    while not condition():
        assert time.monotonic() < deadline
        await asyncio.sleep(0.001)


async def test_lines_publish_text_and_an_empty_line_requests_a_stop():
    events = await run_with("hello Jarvis\r\r\x04")
    assert [type(event) for event in events] == [UserTextSubmitted, StopRequested]
    assert events[0].text == "hello Jarvis"
    assert events[1].source == "key"


async def test_ctrl_c_ends_the_run():
    assert await run_with("\x03") == []


async def test_voice_final_clears_the_line_and_a_late_partial_stays_hidden():
    async with running(lambda: view("user_speaking")) as (bus, ui):
        bus.publish(partial("U-1", "what is"))
        await until(lambda: "what is" in message(ui))
        bus.publish(final("What is ambiguity?"))
        await until(lambda: message(ui) == "> ")
        bus.publish(partial("U-1", "what is ambiguity"))
        bus.publish(partial("U-2", "and risk"))
        await until(lambda: message(ui) == "  ... and risk\n> ")
        assert "what is ambiguity" not in message(ui)


async def test_listening_cue_follows_paused_and_thinking():
    views = [view("user_paused")]
    async with running(lambda: views[-1]) as (bus, ui):
        bus.publish(partial("U-1", "so the"))
        await until(lambda: message(ui) == "  ... so the …holding\n> ")
        views.append(view("user_thinking"))
        assert message(ui).endswith(" …holding\n> ")
        views.append(view("user_speaking"))
        assert message(ui) == "  ... so the\n> "


async def test_the_final_prints_the_corrected_span_styled(monkeypatch):
    printed: list[list[tuple[str, str]]] = []
    monkeypatch.setattr(
        line_ui,
        "print_formatted_text",
        lambda fragments, style: printed.append(list(fragments)),
    )
    monkeypatch.setattr(
        line_ui, "sys", SimpleNamespace(stdout=SimpleNamespace(isatty=lambda: True))
    )
    async with running(lambda: view("user_speaking")) as (bus, ui):
        bus.publish(final("ask Jarvis", [CORRECTION]))
        await until(lambda: bool(printed))
    assert printed[0] == [("", "You: "), ("", "ask "), ("class:corrected", "Jarvis")]


