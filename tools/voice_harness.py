r"""Run the real Jarvis app in voice mode on recorded audio and report the voice path.

Run from the repository root, on a scratch copy of the data directory:

    uv run python -m tools.voice_harness --data-dir /tmp/voice-run/data \
        data/pause_audio/first-pause.flac 0.5 \
        data/pause_audio/second-pause.flac 8

Positional items are audio files (WAV or FLAC) and silences in seconds, played in order as the
microphone; two files in a row are separated by `--gap` seconds. The speakers are a silent sink
that consumes audio at playback speed. The app runs with its normal configuration and models;
Claude is reached live. After the last clip the harness waits for the reply to finish, ends the
app as Ctrl-D does and writes `timeline.txt` into `<data-dir>/harness` while printing it.
"""

import argparse
import asyncio
import io
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import JarvisApp
from jarvis.app.preflight import Preflight
from jarvis.cli import DEFAULTS, _log_to
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.machine.this_machine import this_machine
from tools.clip_script import ClipScript
from tools.file_mic import FileMic
from tools.log_reader import LogReader
from tools.silent_sink import SilentSink
from tools.timeline_recorder import TimelineRecorder
from tools.timeline_report import TimelineReport
from tools.turn_reader import TurnReader

POLL_S = 0.1
QUIET_S = 4.0


def main(argv: list[str] | None = None) -> int:
    """Plays the script into the app, quits it, prints and writes the timeline."""
    args = _parser().parse_args(argv)
    config = JarvisConfig.load(DEFAULTS, args.config)
    if args.data_dir is not None:
        paths = PathsConfig.model_validate(config.paths.model_dump() | {"data_dir": args.data_dir})
        config = config.model_copy(update={"paths": paths})
    errors = Preflight().check(config, "voice", this_machine(config))
    if errors:
        for error in errors:
            print(f"voice_harness: {error}", file=sys.stderr)
        return 1
    _log_to(config)
    script = ClipScript(args.items, args.lead, args.gap)
    recorder = TimelineRecorder()
    recorder.install()
    started = {}
    try:
        code = asyncio.run(_run(args, config, script, recorder, started))
    finally:
        recorder.restore()
    data_dir = config.paths.data_dir
    report = TimelineReport(
        recorder.rows,
        LogReader().read_run(data_dir / "logs"),
        TurnReader().turns(data_dir / "jarvis.db"),
        started["t0"],
    ).render()
    out = data_dir / "harness"
    out.mkdir(parents=True, exist_ok=True)
    (out / "timeline.txt").write_text(report + "\n", encoding="utf-8")
    print("SCRIPT")
    for name, start, end in script.describe():
        print(f"{start:8.2f}  {end:8.2f}  {name}")
    print()
    print(report)
    return code


async def _run(
    args: argparse.Namespace,
    config: JarvisConfig,
    script: ClipScript,
    recorder: TimelineRecorder,
    started: dict[str, float],
) -> int:
    finished = threading.Event()
    waveform = script.waveform()

    def microphone(**kwargs: Any) -> FileMic:
        started["t0"] = time.time()
        return FileMic(waveform, finished, **kwargs)

    app = JarvisApp(
        config,
        "voice",
        this_machine(config),
        heartbeat=args.heartbeat,
        input_stream=microphone,
        output_stream=SilentSink,
    )
    terminal = io.StringIO()
    with (
        create_pipe_input() as pipe,
        create_app_session(input=pipe, output=PlainTextOutput(terminal)),
    ):
        run = asyncio.create_task(app.run())
        await _until(lambda: finished.is_set(), run, args.startup_timeout + len(waveform) / 16_000)
        await _until(lambda: _settled(recorder), run, args.tail)
        pipe.send_text("\x04")
        return await asyncio.wait_for(run, args.shutdown_timeout)


async def _until(condition: Callable[[], bool], run: asyncio.Task, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if run.done():
            await run
            raise RuntimeError("the app ended before the script finished")
        if time.monotonic() >= deadline:
            return
        await asyncio.sleep(POLL_S)


def _settled(recorder: TimelineRecorder) -> bool:
    idle = [r for r in recorder.rows if r[1] == "playback" and r[2] == "idle"]
    return (
        bool(idle)
        and idle[-1][0] > recorder.last_commit_ts > 0
        and time.time() - recorder.last_ts >= QUIET_S
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="voice_harness", description="Run Jarvis in voice mode on recorded audio."
    )
    parser.add_argument("items", nargs="+", help="audio files and silences in seconds, in order")
    parser.add_argument("--data-dir", type=Path, help="scratch copy of the data directory")
    parser.add_argument("--config", type=Path, help="YAML file overriding config/jarvis.yaml")
    parser.add_argument("--lead", type=float, default=1.0, help="silence before the first item")
    parser.add_argument("--gap", type=float, default=0.5, help="silence between two files in a row")
    parser.add_argument("--heartbeat", action="store_true", help="run with the heartbeat")
    parser.add_argument(
        "--startup-timeout", type=float, default=240.0, help="seconds allowed for loading"
    )
    parser.add_argument(
        "--tail", type=float, default=90.0, help="seconds to wait for the last reply"
    )
    parser.add_argument(
        "--shutdown-timeout", type=float, default=300.0, help="seconds from Ctrl-D to exit"
    )
    return parser


if __name__ == "__main__":
    sys.exit(main())
