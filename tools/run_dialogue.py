r"""Drive a scripted text conversation through the real app and record every stage.

Run from the repository root:

    uv run python -m tools.run_dialogue --data-dir /tmp/jarvis-harness \
        --say "Hello Jarvis." --say "What is Knightian uncertainty?" --gap 3

The harness writes `harness.yaml` (the line-interface overlay), `transcript.log` (the terminal
output with a monotonic timestamp per line) and `events.json` (the merged app log, turn database
and transcript) into `<data-dir>/harness`, then prints the per-turn table.
"""

import argparse
import sys
import time
from pathlib import Path

import yaml

from tools.dialogue import DEFAULT_GAP_S, Dialogue
from tools.log_reader import LogReader
from tools.pty_session import PtySession
from tools.trace_builder import TraceBuilder
from tools.transcript_recorder import TranscriptRecorder
from tools.turn_reader import TurnReader

ROOT = Path(__file__).resolve().parents[1]
COMMAND = ("uv", "run", "jarvis", "--text")
STARTED = "Jarvis started in text mode"
REPLY_POLL_S = 0.1
BACKGROUND_OFF = {"character": {"enabled": False}, "narrator": {"enabled": False}}


def main(argv: list[str] | None = None) -> int:
    """Runs one dialogue, writes its transcript and event log, and prints the table."""
    args = _parser().parse_args(argv)
    data_dir = args.data_dir.resolve()
    out = (args.out or data_dir / "harness").resolve()
    out.mkdir(parents=True, exist_ok=True)
    dialogue = _dialogue(args)
    config = None if args.config is None else args.config.resolve()
    command = [
        *COMMAND,
        "--data-dir",
        str(data_dir),
        "--config",
        str(_overlay(config, out, args.typed_as_spoken)),
    ]
    recorder = TranscriptRecorder(base=time.monotonic())
    session = PtySession(command, ROOT, recorder, cols=args.cols, rows=args.rows)
    database = data_dir / "jarvis.db"
    log = data_dir / "logs" / "jarvis.log"
    sends = []
    started_ts = time.time()
    try:
        session.start()
        session.wait_for(lambda: _started(log), args.startup_timeout, "the line interface")
        session.wait_for(recorder.has_prompt, args.startup_timeout, "the prompt")
        for index, text in enumerate(dialogue.turns):
            sends.append(session.send_line(text, index))
            _wait_reply(session, database, index, args.reply_timeout)
            time.sleep(dialogue.gap)
        session.send_eof()
        code = session.wait_exit(args.shutdown_timeout)
    finally:
        session.close()
    finished_ts = time.time()
    recorder.write(out / "transcript.log")
    reader = TurnReader()
    report = TraceBuilder().build(
        dialogue=dialogue,
        sends=sends,
        lines=recorder.lines,
        events=LogReader().read_run(data_dir / "logs"),
        stored=reader.turns(database),
        data_dir=data_dir,
        started_ts=started_ts,
        finished_ts=finished_ts,
        model_roles=reader.model_roles(database, started_ts),
    )
    report.write(out / "events.json")
    print(report.render())
    print()
    print(f"transcript {out / 'transcript.log'}")
    print(f"event log  {out / 'events.json'}")
    return 0 if code == 0 else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_dialogue", description="Run a scripted text dialogue through Jarvis."
    )
    parser.add_argument(
        "--data-dir", type=Path, required=True, help="scratch directory for the run"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--say", action="append", help="one turn; repeat for more")
    source.add_argument("--script", type=Path, help="YAML or JSON file of turns")
    parser.add_argument("--gap", type=float, help=f"seconds between turns; {DEFAULT_GAP_S} alone")
    parser.add_argument("--out", type=Path, help="artefact directory; <data-dir>/harness alone")
    parser.add_argument("--config", type=Path, help="YAML overrides for the run")
    parser.add_argument("--cols", type=int, default=130, help="terminal columns")
    parser.add_argument("--rows", type=int, default=42, help="terminal rows")
    parser.add_argument(
        "--startup-timeout", type=float, default=180.0, help="seconds to the first prompt"
    )
    parser.add_argument(
        "--reply-timeout", type=float, default=180.0, help="seconds to one assistant turn"
    )
    parser.add_argument(
        "--shutdown-timeout", type=float, default=300.0, help="seconds from Ctrl-D to exit"
    )
    parser.add_argument(
        "--typed-as-spoken",
        action="store_true",
        help="frame typed lines as spoken turns of the owner (ui.typed_as_spoken)",
    )
    return parser


def _dialogue(args: argparse.Namespace) -> Dialogue:
    if args.script is not None:
        return Dialogue.load(args.script.resolve(), args.gap)
    gap = DEFAULT_GAP_S if args.gap is None else args.gap
    return Dialogue.from_say(args.say, gap)


def _overlay(config: Path | None, out: Path, typed_as_spoken: bool) -> Path:
    data = {} if config is None else dict(yaml.safe_load(config.read_text(encoding="utf-8")))
    for section, values in BACKGROUND_OFF.items():
        data[section] = dict(data.get(section) or {}) | values
    ui = dict(data.get("ui") or {})
    ui["mode"] = "lines"
    if typed_as_spoken:
        ui["typed_as_spoken"] = True
    data["ui"] = ui
    path = out / "harness.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _started(log: Path) -> bool:
    if not log.exists():
        return False
    return STARTED in log.read_text(encoding="utf-8", errors="replace")


def _wait_reply(session: PtySession, database: Path, index: int, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    reader = TurnReader()
    while reader.count_assistants(database) <= index:
        if not session.running():
            raise RuntimeError(f"turn {index + 1}: the process exited before the reply")
        if time.monotonic() >= deadline:
            raise RuntimeError(f"turn {index + 1}: no assistant turn after {timeout} s")
        time.sleep(REPLY_POLL_S)


if __name__ == "__main__":
    sys.exit(main())
