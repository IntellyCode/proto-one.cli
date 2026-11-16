"""Command-line entry point for Jarvis."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

from loguru import logger

from jarvis.app import JarvisApp
from jarvis.app.jarvis_app import RELOAD_CODE
from jarvis.app.model_fetcher import MODEL_NAMES, ModelFetcher
from jarvis.app.preflight import Preflight
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.memory.database import Database
from jarvis.memory.pause_log import PauseLog
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.pause_replay import PauseReplay
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_calibrator import TurnCalibrator

DEFAULTS = Path("config/jarvis.yaml")
LOCAL = Path("config/local.yaml")
PER_PAUSE = {"baseline_commit_ms", "policy_commit_ms"}


def main(argv: list[str] | None = None) -> int:
    """Runs Jarvis or one of its subcommands and returns the process exit code.

    `jarvis` starts voice mode, `jarvis --text` the brain alone with typed input,
    `jarvis fetch-models [NAME ...]` downloads model weights, and `jarvis calibrate` fits the
    end-of-turn calibration from the pause log and prints its report, followed, when the log
    holds usable pauses, by their replay under the fusion-rule baseline and the calibrated
    policy. `--patient` sets the end-of-turn mode to `patient`. Each refuses with exit code 1
    when its preflight reports errors: the full preflight for a run, the write locations for the
    subcommands. After a reload the process replaces itself with the same command line. The log
    goes to `<data_dir>/logs/jarvis.log` at `logging.level`, rotated at 10 MB and kept for 7 files;
    a traceback carries no variable values. The override file is `--config` when given, else
    `config/local.yaml` when it exists.
    """
    args = _parser().parse_args(argv)
    override = args.config or (LOCAL if LOCAL.exists() else None)
    config = JarvisConfig.load(DEFAULTS, override)
    if args.data_dir is not None:
        paths = PathsConfig.model_validate(config.paths.model_dump() | {"data_dir": args.data_dir})
        config = config.model_copy(update={"paths": paths})
    if args.patient:
        eot = config.turns.eot.model_copy(update={"mode": "patient"})
        config = config.model_copy(
            update={"turns": config.turns.model_copy(update={"eot": eot})}
        )
    mode = "text" if args.text else "voice"
    if args.command is None:
        errors = Preflight().check(config, mode)
    else:
        errors = Preflight().check_writes(config)
    if errors:
        for error in errors:
            print(f"jarvis: {error}", file=sys.stderr)
        return 1
    _log_to(config)
    if args.command == "fetch-models":
        ModelFetcher(config).fetch(args.names or MODEL_NAMES)
        return 0
    if args.command == "calibrate":
        print(asyncio.run(_calibrate(config)))
        return 0
    app = JarvisApp(config, mode, heartbeat=not args.no_heartbeat)
    code = asyncio.run(app.run())
    if code == RELOAD_CODE:
        logger.info("Reloading: {}", sys.orig_argv)
        logger.remove()
        sys.stdout.flush()
        os.execv(sys.executable, sys.orig_argv)
    return code


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis", description="A local voice assistant for your Mac."
    )
    parser.add_argument("--text", action="store_true", help="typed input, replies as text")
    parser.add_argument("--no-heartbeat", action="store_true", help="run without the heartbeat")
    parser.add_argument(
        "--patient", action="store_true", help="wait longer before taking the turn"
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="YAML file overriding config/jarvis.yaml; config/local.yaml when left out",
    )
    parser.add_argument("--data-dir", type=Path, help="directory of the database and logs")
    commands = parser.add_subparsers(dest="command")
    fetch = commands.add_parser("fetch-models", help="download the local model weights")
    fetch.add_argument("names", nargs="*", choices=MODEL_NAMES, help="models to fetch; all if none")
    commands.add_parser("calibrate", help="fit the end-of-turn timing from the logged pauses")
    return parser


async def _calibrate(config: JarvisConfig) -> str:
    data_dir = config.paths.data_dir
    path = data_dir / "turn_calibration.json"
    database = Database()
    data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    await database.open(data_dir / "jarvis.db", data_dir / "backups", config.paths.config_dir)
    try:
        pauses = PauseLog(database)
        turns = TurnLog(database, None)
        report = await TurnCalibrator(pauses, turns, config.turns.eot, path).run()
        lines = [f"Calibration: {report.model_dump_json(indent=2)}"]
        if report.n_pauses:
            policy = EndOfTurnPolicy(config.turns.eot, TurnCalibration.load(path))
            replay = PauseReplay(config.turns, policy).compare(await pauses.all())
            lines.append(f"Replay: {replay.model_dump_json(indent=2, exclude=PER_PAUSE)}")
    finally:
        await database.close()
    return "\n".join(lines)


def _log_to(config: JarvisConfig) -> None:
    logger.remove()
    logs = config.paths.data_dir / "logs"
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    logger.add(
        logs / "jarvis.log",
        level=config.logging.level,
        rotation="10 MB",
        retention=7,
        diagnose=False,
        enqueue=True,
        opener=_private,
    )


def _private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)
