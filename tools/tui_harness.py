"""Drive the real Jarvis TUI headlessly and save an SVG screenshot of each checkpoint.

The interface runs on the Textual pilot against fixed `UiSources` values, the same harness the
UI tests use, so a run costs nothing and opens no device.

Usage:
    uv run python tools/tui_harness.py --out data/tui_harness \
        --step event:ready --step wait:idle --step shot:idle \
        --step event:listening --step wait:listening --step shot:listening \
        --step key:escape,m --step shot:muted \
        --step key:ctrl+d

Steps:
    wait:<screen>      Pause until the screen reaches a named state. Screens are the state
                       words idle, listening, thinking, speaking and closing, and the view
                       names brain, transcript and work.
    key:<keys>         Press comma-separated Textual key names, for example `key:ctrl+t` or
                       `key:escape,m`. Escape moves focus from the input line to the view, so
                       `key:escape,m` toggles the microphone mute in voice mode.
    event:<name>       Publish a harness event: `register` (every system waiting), `ready`
                       (every system ready), `ready=a,b` (the named systems ready), `close=a,b`
                       (the named systems closed), `closing` (the closing view), `fade` (the
                       fade into the background, running while the next steps proceed),
                       `agents` (runs, tasks, passes and a tick for several agents),
                       `history` (a few transcript turns), `listening`, `listening_long` (a
                       partial of more than three rows), `thinking` (reply running, no audio),
                       `speaking` (audio playing), `speaking_long` (a clause of more than three
                       rows) or `idle`.
    advance:<seconds>  Let the app run for that many seconds.
    shot:<name>        Save `<name>.svg` in the output directory and print its path.

The final summary lists every checkpoint reached with its SVG path, and reports whether the
quit request is set.
"""

import argparse
import asyncio
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

from textual.pilot import Pilot
from textual.widgets import ContentSwitcher

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    Correction,
    HeartbeatRecord,
    HeartbeatTicked,
    MaintenanceFinished,
    PartialTranscript,
    PlaybackChanged,
    SdkRunRecord,
    SdkRunRecorded,
    SystemStatus,
    SystemStatusChanged,
    TurnStateChanged,
    TurnView,
    VadFrame,
    WorkerEvent,
)
from jarvis.ui.jarvis_tui import VIEWS, JarvisTui
from jarvis.ui.status_bar import LOOKS
from jarvis.ui.ui_sources import UiSources

SIZE = (130, 42)
CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
COLOR_SYSTEM = "truecolor"
SYSTEM_NAMES = [
    "database",
    "vad",
    "smart_turn",
    "parakeet",
    "pocket_tts",
    "embedder",
    "reflection",
    "mind",
    "heartbeat",
]
CLOSE_ORDER = list(reversed(SYSTEM_NAMES))
WAIT_POLL_S = 0.05
SHOT_SETTLE_S = 0.2
WAVE_FRAMES = 40
LISTENING_RAW = "so what did Jervis write about uncertainty"
LISTENING_TEXT = "so what did Jarvis write about uncertainty"
LISTENING_LONG = (
    "so what did Knight write about uncertainty in the second chapter, and how does the "
    "distinction between risk and uncertainty change when a frequency cannot be assigned to "
    "the event, because I remember a passage about entrepreneurs earning profit from exactly "
    "that gap, and then the same argument came back in the chapter on insurance"
)
SPEAKING_CLAUSE = "Knight calls it uncertainty when no frequency exists to price it."
SPEAKING_LONG = (
    "Knight separates risk, where the odds can be counted from past cases, from uncertainty, "
    "where the situation is too unique for any frequency to exist. Profit, in his account, is "
    "the reward the entrepreneur earns for carrying exactly that second kind, and insurance "
    "can only ever remove the first. That is why he treats judgment as the scarce input and "
    "why the argument returns in the chapter on insurance."
)
HISTORY = [
    ("You", "What did Knight write about uncertainty?"),
    ("Jarvis", "He calls it the case where no frequency exists to price the event."),
    ("You", "And how does that relate to profit?"),
    ("Jarvis", "Profit is the reward for bearing exactly that unmeasurable kind of risk."),
]
AGENT_RUNS = [
    ("responder", "claude-haiku-4-5", "low", 0.012),
    ("reflect", "claude-opus-4-7", "medium", 0.09),
    ("worker", "claude-opus-4-7", "high", 0.42),
    ("heartbeat", "claude-sonnet-5-5", "medium", 0.03),
    ("sleep_agent", "claude-sonnet-5-5", "medium", 0.21),
    ("lessons", "claude-sonnet-5-5", "medium", 0.08),
    ("personality", "claude-sonnet-5-5", "medium", 0.06),
    ("sleep_light", "claude-sonnet-5-5", "low", 0.02),
    ("verifier", "claude-opus-4-7", "medium", 0.15),
]
TASKS = [
    ("K-1", "done", "Compare Knight and Keynes on uncertainty"),
    ("K-2", "running", "Read the insurance chapter and list its claims"),
    ("K-3", "queued", "Check the wiki for pages citing Knight"),
]
PASSES = [
    ("sleep_agent", "2 gists written from the last conversation"),
    ("lessons", "1 lesson consolidated"),
    ("sleep_light", "lexicon: 1 alias added"),
    ("personality", "character appraised after the talk"),
]
SCREENS = frozenset(word for word, _, _ in LOOKS.values() if word) | frozenset(VIEWS)
EVENTS = frozenset({
    "register", "ready", "closing", "fade", "agents", "history", "listening", "listening_long",
    "thinking", "speaking", "speaking_long", "idle",
})


@dataclass
class _Harness:
    """The running app and the state the steps drive it through."""

    app: JarvisTui
    bus: EventBus
    pilot: Pilot
    clause: list[str]
    mutes: list[bool]
    out: Path
    checkpoints: list[tuple[str, str]] = field(default_factory=list)
    fading: asyncio.Task | None = None


def _idle_turn() -> TurnView:
    return TurnView(state="idle", p_end=None, hold_reason=None, held_since_ts=None)


def _listening_correction() -> Correction:
    start = LISTENING_TEXT.index("Jarvis")
    return Correction(
        raw_span="Jervis",
        term="Jarvis",
        term_id="L-Jarvis",
        alias_id=None,
        method="fuzzy",
        cost=0.1,
        start_ts=0.0,
        end_ts=0.0,
        start=start,
        end=start + len("Jarvis"),
    )


def _sources(clause: list[str]) -> UiSources:
    return UiSources(
        turn=_idle_turn,
        human=lambda: None,
        running=lambda: [],
        clause=lambda: clause[-1] if clause else None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
    )


def _screen_reached(app: JarvisTui, name: str) -> bool:
    if name in VIEWS:
        return app.query_one(ContentSwitcher).current == name
    return app.bar.word.lower() == name


def _status(name: str, phase: str, took_s: float | None = None) -> SystemStatusChanged:
    status = SystemStatus(system=name, status=phase, detail=None, took_s=took_s)
    return SystemStatusChanged(ts=time.time(), status=status)


def _agents(harness: _Harness) -> None:
    ts = time.time()
    publish = harness.bus.publish
    for role, model, effort, cost in AGENT_RUNS:
        record = SdkRunRecord(
            run_id=f"S-{role}", role=role, model=model, effort=effort, job_id="J-1",
            started_ts=ts - 90, finished_ts=ts - 30, num_turns=6, cost_usd=cost,
            stop_reason="end_turn", is_error=False,
        )
        publish(SdkRunRecorded(ts=ts, record=record))
    for task_id, status, summary in TASKS:
        publish(WorkerEvent(
            ts=ts, task_id=task_id, conversation_id="C-1", origin_turn_id="T-1",
            kind="research", status=status, effort="high", summary=summary, speech=None,
            detail=None, sources=[], priority=3, cost_usd=None, error=None,
        ))
    for role, summary in PASSES:
        publish(MaintenanceFinished(ts=ts, role=role, job_id="J-2", summary=summary,
                                    cost_usd=0.05))
    publish(HeartbeatTicked(ts=ts, record=HeartbeatRecord(
        tick_id="H-1", tick_type="wiki_read", ts=ts, page="PoliticalRiskWiki/index.md",
        outcome="finding", summary="A new link between two pages.", question=None,
        importance=8, proposal_id=None, cost_usd=0.03, stop_reason=None, is_error=False,
    )))


def _listen(harness: _Harness, text: str, corrections: list[Correction]) -> None:
    ts = time.time()
    harness.bus.publish(
        TurnStateChanged(ts=ts, old=harness.app.state.turn_state, new="user_speaking")
    )
    harness.bus.publish(
        PartialTranscript(
            ts=ts,
            utterance_id="U-HARNESS",
            text=text,
            raw_text=text,
            words=[],
            corrections=corrections,
        )
    )
    for k in range(WAVE_FRAMES):
        rms = 0.003 + 0.08 * abs(math.sin(k * 0.55) * math.sin(k * 0.17))
        harness.bus.publish(VadFrame(ts=ts, prob=0.9, rms=rms, muted=False))


def _speak(harness: _Harness, clause: str) -> None:
    ts = time.time()
    harness.clause.append(clause)
    harness.bus.publish(
        TurnStateChanged(ts=ts, old=harness.app.state.turn_state, new="answer_speaking")
    )
    harness.bus.publish(PlaybackChanged(ts=ts, playing=True, utterance_id="U-HARNESS"))
    harness.app._poll()


def _publish(harness: _Harness, step: str) -> None:
    name, _, argument = step.partition("=")
    systems = argument.split(",")
    ts = time.time()
    old = harness.app.state.turn_state
    if name == "register":
        for system in SYSTEM_NAMES:
            harness.bus.publish(_status(system, "waiting"))
    elif name == "ready" and argument:
        for system in systems:
            harness.bus.publish(_status(system, "ready", 0.5))
    elif name == "ready":
        for system in SYSTEM_NAMES:
            harness.bus.publish(_status(system, "ready", 1.0))
    elif name == "close":
        for system in systems:
            harness.bus.publish(_status(system, "closed", 0.2))
    elif name == "closing":
        harness.app.show_closing()
    elif name == "fade":
        harness.fading = asyncio.create_task(harness.app.fade())
    elif name == "agents":
        _agents(harness)
    elif name == "history":
        for label, words in HISTORY:
            harness.app.transcript.add_turn(label, words)
    elif name == "thinking":
        harness.bus.publish(TurnStateChanged(ts=ts, old=old, new="answer_speaking"))
    elif name == "listening":
        _listen(harness, LISTENING_TEXT, [_listening_correction()])
    elif name == "listening_long":
        _listen(harness, LISTENING_LONG, [])
    elif name == "speaking":
        _speak(harness, SPEAKING_CLAUSE)
    elif name == "speaking_long":
        _speak(harness, SPEAKING_LONG)
    elif name == "idle":
        harness.bus.publish(PlaybackChanged(ts=ts, playing=False, utterance_id=None))
        harness.bus.publish(TurnStateChanged(ts=ts, old=old, new="idle"))
    else:
        raise SystemExit(f"unknown event {name!r}; choose {', '.join(sorted(EVENTS))}")


async def _wait(harness: _Harness, name: str, timeout: float) -> None:
    if name not in SCREENS:
        raise SystemExit(f"unknown screen {name!r}; choose {', '.join(sorted(SCREENS))}")
    deadline = time.monotonic() + timeout
    while not _screen_reached(harness.app, name):
        if time.monotonic() >= deadline:
            raise SystemExit(f"timed out after {timeout:.1f}s waiting for {name!r}")
        await harness.pilot.pause(WAIT_POLL_S)


async def _run_step(harness: _Harness, step: str, timeout: float) -> None:
    verb, _, value = step.partition(":")
    if not value:
        raise SystemExit(f"step {step!r} needs a value, for example shot:idle")
    match verb:
        case "wait":
            await _wait(harness, value, timeout)
        case "key":
            await harness.pilot.press(*value.split(","))
            await harness.pilot.pause()
        case "event":
            _publish(harness, value)
            await harness.pilot.pause()
        case "advance":
            await harness.pilot.pause(float(value))
        case "shot":
            await harness.pilot.pause(SHOT_SETTLE_S)
            path = harness.app.save_screenshot(filename=f"{value}.svg", path=str(harness.out))
            harness.checkpoints.append((value, path))
            print(f"checkpoint {value}: {path}")
        case _:
            raise SystemExit(
                f"unknown step {verb!r}; use wait, key, event, advance or shot"
            )


async def _drive(out: Path, steps: list[str], timeout: float) -> _Harness:
    bus = EventBus(asyncio.get_running_loop())
    clause: list[str] = []
    mutes: list[bool] = []

    async def mute(muted: bool) -> None:
        mutes.append(muted)

    app = JarvisTui(bus, CONFIG, _sources(clause), COLOR_SYSTEM, mute)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        harness = _Harness(
            app=app, bus=bus, pilot=pilot, clause=clause, mutes=mutes, out=out
        )
        for step in steps:
            await _run_step(harness, step, timeout)
        if harness.fading is not None:
            await harness.fading
    return harness


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Drive the Jarvis TUI headlessly and save SVG screenshots."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/tui_harness"),
        help="directory for the checkpoint SVGs",
    )
    parser.add_argument(
        "--step",
        action="append",
        required=True,
        help="one step; repeat for the sequence",
    )
    parser.add_argument(
        "--wait-timeout",
        type=float,
        default=5.0,
        help="seconds a wait step allows before it fails",
    )
    args = parser.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    harness = asyncio.run(_drive(out, args.step, args.wait_timeout))
    print(f"{len(harness.checkpoints)} checkpoints in {out}")
    for name, path in harness.checkpoints:
        print(f"  {name}: {path}")
    quit_requested = "yes" if harness.app.quit_requested.is_set() else "no"
    print(f"quit requested: {quit_requested}")


if __name__ == "__main__":
    main()
