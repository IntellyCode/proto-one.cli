"""Command-line entry point for Jarvis."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis import app as application
from jarvis.app.command_installer import CommandInstaller
from jarvis.app.data_folder import DataFolder
from jarvis.app.initializer import Initializer
from jarvis.app.instance_lock import InstanceLock
from jarvis.app.log_setup import LogSetup
from jarvis.app.model_fetcher import MODEL_NAMES, ModelFetcher
from jarvis.app.preflight import Preflight
from jarvis.app.reload_state import RELOAD_CODE
from jarvis.app.transcription_app import TranscriptionApp
from jarvis.config import ConfigError, JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.machine.machine import Machine
from jarvis.machine.this_machine import this_machine
from jarvis.skills.skills import BUNDLED_PLUGIN

PROJECT = Path(__file__).parents[2]
DEFAULTS = PROJECT / "config" / "jarvis.yaml"
LOCAL = PROJECT / "config" / "local.yaml"


def main(argv: list[str] | None = None) -> int:
    """Runs Jarvis or one of its subcommands and returns the process exit code.

    `jarvis` starts voice mode, `jarvis --text` the brain alone with typed input,
    `jarvis --transcription` transcription by itself (`TranscriptionApp`), until Ctrl-C.
    One of the three runs on a data folder at a time (`InstanceLock`); a second one gets one line
    and exit code 1, and the subcommands take no lock.
    `jarvis fetch-models [--list] [NAME ...]` downloads model weights, or with `--list` prints
    each model's state and folder and downloads nothing,
    `jarvis install-command [--path FILE]` writes the launcher of `CommandInstaller` (default
    `~/.local/bin/jarvis`) and exits 1 when another program holds that path,
    `jarvis init [--claude-md PATH] [--claude-md-section] [--data-dir PATH]` offers
    to add the Jarvis section to `PATH` (default `~/.claude/CLAUDE.md`): it asks `[y/N]` on a
    terminal, adds it without asking under `--claude-md-section`, and a run without a terminal
    skips it and names the flag; a file that holds the section is reported without a question.
    Then it runs the `Initializer` steps, the first-install and upgrade path that a second run
    leaves unchanged; a CLAUDE.md it cannot read or write gets one line
    naming the path and the reason and exit code 1. `init` skips the preflight and the log
    setup. Each refuses with exit code 1
    when its preflight reports errors: the full preflight for a run, the write locations for the
    subcommands. After a reload the process replaces itself with the same command line. The log
    goes to `<data_dir>/logs/jarvis.log` at INFO, and `logging.debug` adds `debug.log` with every
    DEBUG line; `LogSetup` rotates, sweeps and sizes both; a traceback carries no variable values.
    The override file is `--config` when given, else `config/local.yaml` in the project folder when
    it exists; a file with an unknown key or a refused value gets one line per fault and exit
    code 1, and each removed key it holds gets one line, on stderr and in the log. `fetch-models`
    without names
    downloads the models the configuration needs; the optional models download by name. A start
    whose `DataFolder` steps are pending prints one line naming `jarvis init` and starts.
    """
    args = _parser().parse_args(argv)
    override = args.config or (LOCAL if LOCAL.exists() else None)
    try:
        config = JarvisConfig.load(DEFAULTS, override)
    except ConfigError as exc:
        for line in str(exc).splitlines():
            print(f"jarvis: {line}", file=sys.stderr)
        return 1
    for notice in config.notices:
        print(f"jarvis: {notice}", file=sys.stderr)
    if args.data_dir is not None:
        data_dir = args.data_dir.resolve()
        paths = PathsConfig.model_validate(config.paths.model_dump() | {"data_dir": data_dir})
        config = config.model_copy(update={"paths": paths})
    if args.command == "install-command":
        try:
            print(CommandInstaller(PROJECT).install(args.path.expanduser()))
        except (OSError, FileExistsError) as exc:
            print(f"jarvis: {exc}", file=sys.stderr)
            return 1
        return 0
    machine = this_machine(config)
    if args.command == "init":
        path = args.claude_md.expanduser()
        initializer = Initializer(config, path, BUNDLED_PLUGIN, machine)
        try:
            print(initializer.claude_md(_consent(args.claude_md_section)))
        except (OSError, UnicodeError) as exc:
            reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
            print(f"jarvis: cannot read or write {path}: {reason}", file=sys.stderr)
            return 1
        try:
            lines = asyncio.run(initializer.run())
        except Exception as exc:
            reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
            line = f"jarvis: init failed at {initializer.step}: {reason}".splitlines()[0]
            print(line, file=sys.stderr)
            return 1
        for line in lines:
            print(line)
        return 0
    if args.command == "fetch-models" and args.list:
        fetcher = ModelFetcher(config, machine)
        print("\n".join(fetcher.listing(args.names or fetcher.required())))
        return 0
    mode = "text" if args.text else "transcription" if args.transcription else "voice"
    if args.command is None:
        errors = Preflight().check(config, mode, machine)
    else:
        errors = Preflight().check_writes(config)
    if errors:
        for error in errors:
            print(f"jarvis: {error}", file=sys.stderr)
        return 1
    lock = InstanceLock(config.paths.data_dir)
    if args.command is None and (running := lock.acquire(mode)) is not None:
        print(f"jarvis: {running}", file=sys.stderr)
        return 1
    try:
        return _run(args, config, mode, machine, lock)
    finally:
        lock.release()


def _run(
    args: argparse.Namespace,
    config: JarvisConfig,
    mode: str,
    machine: Machine,
    lock: InstanceLock,
) -> int:
    _log_to(config)
    for notice in config.notices:
        logger.warning("{}", notice)
    if args.command == "fetch-models":
        fetcher = ModelFetcher(config, machine)
        fetcher.fetch(args.names or fetcher.required())
        return 0
    if mode == "transcription":
        for warning in Preflight().warnings(config):
            print(f"jarvis: {warning}", file=sys.stderr)
        try:
            return asyncio.run(TranscriptionApp(config, machine).run())
        except KeyboardInterrupt:
            return 0
    if pending := DataFolder(config).pending():
        print(f"jarvis: init steps pending ({', '.join(pending)}); run `uv run jarvis init`")
    for warning in Preflight().warnings(config):
        print(f"jarvis: {warning}", file=sys.stderr)
    app = application.JarvisApp(config, mode, machine)
    code = asyncio.run(app.run())
    if code == RELOAD_CODE:
        logger.info("Reloading: {}", sys.orig_argv)
        logger.remove()
        sys.stdout.flush()
        os.execve(sys.executable, sys.orig_argv, lock.hand_over())
    return code


def _consent(flag: bool) -> Callable[[str], bool] | None:
    if flag:
        return lambda question: True
    if not sys.stdin.isatty():
        return None
    return _ask


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis", description="A local voice assistant for your Mac."
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--text", action="store_true", help="typed input, replies as text")
    modes.add_argument(
        "--transcription",
        action="store_true",
        help="only transcription: your key records, your next press pastes",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="YAML file overriding config/jarvis.yaml; config/local.yaml when left out",
    )
    parser.add_argument("--data-dir", type=Path, help="directory of the database and logs")
    commands = parser.add_subparsers(dest="command")
    fetch = commands.add_parser("fetch-models", help="download the local model weights")
    fetch.add_argument(
        "--list",
        action="store_true",
        help="print each model's state and folder; download nothing",
    )
    fetch.add_argument(
        "names", nargs="*", choices=MODEL_NAMES, help="models to fetch; the default set if none"
    )
    install = commands.add_parser(
        "install-command", help="write a `jarvis` launcher that starts this install from any folder"
    )
    install.add_argument(
        "--path",
        type=Path,
        default=Path("~/.local/bin/jarvis"),
        help="where the launcher goes; ~/.local/bin/jarvis when left out",
    )
    init = commands.add_parser("init", help="first-install steps; safe to run again")
    init.add_argument(
        "--claude-md",
        type=Path,
        default=Path("~/.claude/CLAUDE.md"),
        help="the CLAUDE.md that receives the Jarvis section",
    )
    init.add_argument(
        "--claude-md-section",
        action="store_true",
        help="add the Jarvis section to the CLAUDE.md without asking",
    )
    init.add_argument(
        "--data-dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="directory of the database and logs; config/jarvis.yaml's when left out",
    )
    return parser


def _log_to(config: JarvisConfig) -> None:
    LogSetup(config).install()
