"""Run one scripted session of the Jarvis TUI headlessly and save a frame at each moment.

The screen runs on the Textual pilot against fixed `UiSources` values, so a run opens no
terminal, window or device. Each frame is `<name>.svg`, Textual's screenshot export, and
`<name>.txt`, the rows of the screen, in the output folder.

Usage:
    uv run python tools/tui_harness.py data/tui_harness

The frames, in order: listening, provisional, recorded, answer, tool, cut, typed, typed_reply,
agent_report, usage, dropped, reload.
"""

import argparse
import asyncio
import time
from dataclasses import dataclass
from pathlib import Path

from textual.pilot import Pilot

from jarvis.bus import EventBus
from jarvis.config.ui_config import UiConfig
from jarvis.contracts import (
    ClauseStarted,
    Correction,
    Event,
    PartialTranscript,
    PlaybackChanged,
    SdkRunRecord,
    SdkRunRecorded,
    ToolAnswered,
    ToolCalled,
    TurnProvisional,
    TurnRecord,
    TurnRecorded,
    TurnState,
    TurnStateChanged,
    TurnView,
    TurnWithdrawn,
    UserTextSubmitted,
)
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.ui_sources import UiSources

SIZE = (130, 42)
CONFIG = UiConfig(show_partials=True, status_line=True, mode="plate", fps=15, color_system="auto")
COLOR_SYSTEM = "truecolor"
CHARS_PER_S = 15.0
SETTLE_S = 0.2
CONVERSATION = "C-HARNESS"

LIVE_RAW = "so what did Jervis write about uncertainty"
LIVE = "so what did Jarvis write about uncertainty"
USER_SPOKEN = "So what did Jarvis write about uncertainty?"
ANSWER = (
    "Knight calls it uncertainty when no frequency exists to price the event.",
    "That is the case he sets apart from measurable risk.",
)
TOOL_CLAUSES = ("Let me check the reading notes.", "The chapter on uncertainty is marked as read.")
TOOL_RESULT = "Chapter 7, marked read on 12 December."
CUT_CLAUSE = (
    "Knight gives two reasons. The first is that risk can be counted, and the second is that"
)
CUT_SPOKEN = "Knight gives two reasons. The first is that risk can be counted,"
TYPED = "which chapter was that in the notes?"
TYPED_CLAUSE = "It is in the March reading, chapter 7."
NEWS = "The reading agent has finished the chapter summaries."
DROPPED = "maybe we should skip the"


def _now() -> float:
    return time.time()


def _sources() -> UiSources:
    return UiSources(
        turn=lambda: TurnView(state="idle"),
        connection_trouble=lambda: False,
        playing=lambda: False,
        chars_per_s=CHARS_PER_S,
        systems=lambda: {},
    )


def _app(bus: EventBus) -> JarvisTui:
    return JarvisTui(bus, CONFIG, _sources(), COLOR_SYSTEM)


def _listening_correction() -> Correction:
    start = LIVE.index("Jarvis")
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


def _turn(
    turn_id: str, speaker: str, source: str, channel: str, text: str, now: float, **extra: object
) -> TurnRecord:
    return TurnRecord(
        turn_id=turn_id,
        conversation_id=CONVERSATION,
        speaker=speaker,
        source=source,
        channel=channel,
        t_start=now - 4.0,
        t_end=now,
        text=text,
        created_ts=now,
        utterance_id=turn_id,
        **extra,
    )


@dataclass
class _Scene:
    """The running screen and the frames and turn records the script has produced."""

    app: JarvisTui
    pilot: Pilot
    bus: EventBus
    out: Path
    frames: list[str]
    records: list[TurnRecord]

    def publish(self, event: Event) -> None:
        self.bus.publish(event)

    def change(self, new: TurnState) -> None:
        self.publish(TurnStateChanged(ts=_now(), old=self.app.state.turn_state, new=new))

    def record(self, turn: TurnRecord) -> None:
        self.records.append(turn)
        self.publish(TurnRecorded(ts=_now(), record=turn))

    async def frame(self, name: str) -> None:
        await self.pilot.pause(SETTLE_S)
        self.app.save_screenshot(filename=f"{name}.svg", path=str(self.out))
        rows = self.app.screen._compositor.render_strips()
        (self.out / f"{name}.txt").write_text("\n".join(row.text.rstrip() for row in rows) + "\n")
        self.frames.append(name)


async def _speak(scene: _Scene) -> None:
    now = _now()
    scene.change("user_speaking")
    scene.publish(
        PartialTranscript(
            ts=now,
            utterance_id="U-1",
            text=LIVE,
            raw_text=LIVE_RAW,
            words=[],
            corrections=[_listening_correction()],
        )
    )
    await scene.frame("listening")

    scene.publish(TurnProvisional(ts=now, utterance_id="U-1", text=USER_SPOKEN, end_ts=now))
    await scene.frame("provisional")

    scene.record(_turn("U-1", "user", "owner", "voice", USER_SPOKEN, now))
    await scene.frame("recorded")

    scene.change("answer_speaking")
    scene.publish(PlaybackChanged(ts=now, playing=True, utterance_id="R-1"))
    for index, clause in enumerate(ANSWER):
        scene.publish(
            ClauseStarted(
                ts=now, utterance_id="R-1", clause_id=f"R-1.{index}", text=clause, seconds=None
            )
        )
    scene.publish(PlaybackChanged(ts=now, playing=False, utterance_id=None))
    scene.record(_turn("R-1", "assistant", "system1", "voice", " ".join(ANSWER), now))
    scene.change("idle")
    await scene.frame("answer")

    scene.change("answer_speaking")
    scene.publish(PlaybackChanged(ts=now, playing=True, utterance_id="R-2"))
    scene.publish(
        ClauseStarted(
            ts=now, utterance_id="R-2", clause_id="R-2.0", text=TOOL_CLAUSES[0], seconds=None
        )
    )
    scene.publish(
        ToolCalled(
            ts=now,
            reply_id="R-2",
            call_id="T-1",
            name="reading_notes",
            args='{"topic": "uncertainty"}',
        )
    )
    scene.publish(
        ToolAnswered(ts=now, reply_id="R-2", call_id="T-1", result=TOOL_RESULT, failed=False)
    )
    scene.publish(
        ClauseStarted(
            ts=now, utterance_id="R-2", clause_id="R-2.1", text=TOOL_CLAUSES[1], seconds=None
        )
    )
    scene.publish(PlaybackChanged(ts=now, playing=False, utterance_id=None))
    scene.record(_turn("R-2", "assistant", "system1", "voice", " ".join(TOOL_CLAUSES), now))
    scene.change("idle")
    await scene.frame("tool")

    scene.change("answer_speaking")
    scene.publish(PlaybackChanged(ts=now, playing=True, utterance_id="R-3"))
    scene.publish(
        ClauseStarted(ts=now, utterance_id="R-3", clause_id="R-3.0", text=CUT_CLAUSE, seconds=None)
    )
    scene.publish(PlaybackChanged(ts=now, playing=False, utterance_id=None))
    scene.record(
        _turn(
            "R-3",
            "assistant",
            "system1",
            "voice",
            CUT_SPOKEN,
            now,
            was_interrupted=True,
            interrupted_at_fraction=0.5,
            interrupted_clause_index=0,
            interrupted_clause_text=CUT_CLAUSE,
        )
    )
    scene.change("idle")
    await scene.frame("cut")

    typed = UserTextSubmitted(ts=now, text=TYPED, utterance_id="U-2")
    scene.app.transcript.conversation.apply(typed, time.monotonic())
    scene.app.transcript.sync()
    scene.publish(typed)
    await scene.frame("typed")

    scene.publish(PlaybackChanged(ts=now, playing=True, utterance_id="R-4", typed=True))
    scene.publish(ToolCalled(ts=now, reply_id="R-4", call_id="T-2", name="notes_search", args="{}"))
    scene.publish(
        ToolAnswered(
            ts=now, reply_id="R-4", call_id="T-2", result="Found: March reading.", failed=False
        )
    )
    scene.publish(
        ClauseStarted(ts=now, utterance_id="R-4", clause_id="R-4.0", text=TYPED_CLAUSE, seconds=0.0)
    )
    scene.publish(PlaybackChanged(ts=now, playing=False, utterance_id=None))
    scene.record(_turn("R-4", "assistant", "system1", "text", TYPED_CLAUSE, now))
    await scene.frame("typed_reply")

    scene.change("answer_speaking")
    scene.publish(PlaybackChanged(ts=now, playing=True, utterance_id="R-5"))
    scene.publish(
        ClauseStarted(ts=now, utterance_id="R-5", clause_id="R-5.0", text=NEWS, seconds=None)
    )
    scene.publish(PlaybackChanged(ts=now, playing=False, utterance_id=None))
    scene.record(_turn("R-5", "assistant", "agent_report", "voice", NEWS, now))
    scene.change("idle")
    await scene.frame("agent_report")

    run = SdkRunRecord(
        run_id="S-1",
        role="responder",
        model="claude-sonnet-5-5",
        effort="medium",
        job_id="J-1",
        started_ts=now - 90,
        finished_ts=now - 30,
        num_turns=6,
        cost_usd=0.012,
        stop_reason="end_turn",
        is_error=False,
    )
    scene.publish(SdkRunRecorded(ts=now, record=run))
    await scene.frame("usage")

    scene.publish(TurnProvisional(ts=now, utterance_id="U-3", text=DROPPED, end_ts=now))
    scene.publish(TurnWithdrawn(ts=now, utterance_id="U-3", dropped=True))
    await scene.frame("dropped")


async def capture(out: Path) -> list[str]:
    """Runs the session, saves every frame into `out` and returns the frame names in order.

    The reload frame opens a new screen whose history is the turns of the session.
    """
    frames: list[str] = []
    records: list[TurnRecord] = []
    bus = EventBus(asyncio.get_running_loop())
    app = _app(bus)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.show_view("transcript")
        await pilot.pause()
        await _speak(_Scene(app, pilot, bus, out, frames, records))
    bus = EventBus(asyncio.get_running_loop())
    app = _app(bus)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.show_view("transcript")
        app.show_history(records)
        await _Scene(app, pilot, bus, out, frames, records).frame("reload")
    return frames


def main() -> None:
    parser = argparse.ArgumentParser(description="Save each frame of the scripted Jarvis session.")
    parser.add_argument("out", type=Path, help="folder for the frames, created when missing")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    frames = asyncio.run(capture(out))
    print(f"{len(frames)} frames in {out}: {', '.join(frames)}")


if __name__ == "__main__":
    main()
