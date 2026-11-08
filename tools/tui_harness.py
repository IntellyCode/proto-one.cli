"""Drive the real Jarvis TUI headlessly and save an SVG screenshot of each checkpoint.

The interface runs on the Textual pilot against fixed `UiSources` values, the same harness the
UI tests use, so a run costs nothing and opens no device.

Usage:
    uv run python tools/tui_harness.py --out data/tui_harness \
        --step wait:idle --step shot:idle \
        --step event:listening --step wait:listening --step shot:listening \
        --step key:escape,m --step wait:muted --step shot:muted \
        --step key:ctrl+d

Steps:
    wait:<screen>      Pause until the screen reaches a named state. Screens are idle,
                       listening, holding, thinking, speaking, interjecting, closing, muted,
                       and the view names brain, transcript, agents, memory, self, pulse and
                       ledger.
    key:<keys>         Press comma-separated Textual key names, for example `key:ctrl+t` or
                       `key:escape,m`. Escape moves focus from the input line to the view, so
                       `key:escape,m` toggles the microphone mute in voice mode.
    event:<name>       Publish a harness event: `listening`, `speaking` or `idle`.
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
from jarvis.contracts import Correction, PartialTranscript, TurnStateChanged, TurnView, VadFrame
from jarvis.ui.jarvis_tui import STATE_WORDS, VIEWS, JarvisTui
from jarvis.ui.ui_sources import UiSources

SIZE = (130, 42)
CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
COLOR_SYSTEM = "truecolor"
SPENT_TODAY = 0.42
WAIT_POLL_S = 0.05
SHOT_SETTLE_S = 0.2
WAVE_FRAMES = 40
LISTENING_RAW = "so what did Jervis write about uncertainty"
LISTENING_TEXT = "so what did Jarvis write about uncertainty"
SPEAKING_CLAUSE = "Knight calls it uncertainty when no frequency exists to price it."
SCREENS = frozenset(STATE_WORDS.values()) | frozenset(VIEWS) | {"muted", "closing"}
EVENTS = frozenset({"listening", "speaking", "idle"})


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
        spent_today=lambda: SPENT_TODAY,
        clause=lambda: clause[-1] if clause else None,
        connection_trouble=lambda: False,
    )


def _screen_reached(app: JarvisTui, name: str) -> bool:
    if name == "muted":
        return app.state.user_muted
    if name == "closing":
        return app.state.closing
    if name in VIEWS:
        return app.query_one(ContentSwitcher).current == name
    return STATE_WORDS[app.state.turn_state] == name


def _publish(harness: _Harness, name: str):
    ts = time.time()
    old = harness.app.state.turn_state
    if name == "listening":
        harness.bus.publish(
            TurnStateChanged(ts=ts, old=old, new="user_speaking")
        )
        harness.bus.publish(
            PartialTranscript(
                ts=ts,
                utterance_id="U-HARNESS",
                text=LISTENING_TEXT,
                raw_text=LISTENING_RAW,
                words=[],
                corrections=[_listening_correction()],
            )
        )
        for k in range(WAVE_FRAMES):
            rms = 0.003 + 0.08 * abs(math.sin(k * 0.55) * math.sin(k * 0.17))
            harness.bus.publish(VadFrame(ts=ts, prob=0.9, rms=rms, muted=False))
    elif name == "speaking":
        harness.clause.append(SPEAKING_CLAUSE)
        harness.bus.publish(
            TurnStateChanged(ts=ts, old=old, new="answer_speaking")
        )
        harness.app.write(SPEAKING_CLAUSE)
    elif name == "idle":
        harness.bus.publish(TurnStateChanged(ts=ts, old=old, new="idle"))
    else:
        raise SystemExit(f"unknown event {name!r}; choose {', '.join(sorted(EVENTS))}")


async def _wait(harness: _Harness, name: str, timeout: float):
    if name not in SCREENS:
        raise SystemExit(f"unknown screen {name!r}; choose {', '.join(sorted(SCREENS))}")
    deadline = time.monotonic() + timeout
    while not _screen_reached(harness.app, name):
        if time.monotonic() >= deadline:
            raise SystemExit(f"timed out after {timeout:.1f}s waiting for {name!r}")
        await harness.pilot.pause(WAIT_POLL_S)


async def _run_step(harness: _Harness, step: str, timeout: float):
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

    async def mute(muted: bool):
        mutes.append(muted)

    app = JarvisTui(bus, CONFIG, _sources(clause), COLOR_SYSTEM, mute)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        harness = _Harness(
            app=app, bus=bus, pilot=pilot, clause=clause, mutes=mutes, out=out
        )
        for step in steps:
            await _run_step(harness, step, timeout)
    return harness


def main():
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
