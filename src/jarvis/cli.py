"""Command-line entry point for Jarvis."""

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.app import JarvisApp
from jarvis.app.command_installer import CommandInstaller
from jarvis.app.data_folder import DataFolder
from jarvis.app.initializer import Initializer
from jarvis.app.jarvis_app import RELOAD_CODE
from jarvis.app.mac_permissions import MacPermissions
from jarvis.app.model_fetcher import MODEL_NAMES, ModelFetcher
from jarvis.app.preflight import Preflight
from jarvis.brain.memory_seed import MemorySeed
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.skills.skills import BUNDLED_PLUGIN

PROJECT = Path(__file__).parents[2]
DEFAULTS = PROJECT / "config" / "jarvis.yaml"
LOCAL = PROJECT / "config" / "local.yaml"


def main(argv: list[str] | None = None) -> int:
    """Runs Jarvis or one of its subcommands and returns the process exit code.

    `jarvis` starts voice mode, `jarvis --text` the brain alone with typed input,
    `jarvis fetch-models [--list] [NAME ...]` downloads model weights, or with `--list` prints
    each model's state and folder and downloads nothing,
    `jarvis install-command [--path FILE]` writes the launcher of `CommandInstaller` (default
    `~/.local/bin/jarvis`) and exits 1 when another program holds that path,
    `jarvis memory-seed` writes `data/memory/MEMORY.md` from the old memories in the database
    when the file is absent, and exits 1 when it exists or the seed fails, and
    `jarvis init [--claude-md PATH] [--claude-md-section] [--preset FILE] [--data-dir PATH]` offers
    to add the Jarvis section to `PATH` (default `~/.claude/CLAUDE.md`): it asks `[y/N]` on a
    terminal, adds it without asking under `--claude-md-section`, and a run without a terminal
    skips it and names the flag; a file that holds the section is reported without a question.
    Then it runs the `Initializer` steps with the
    preset `FILE`
    (default `config/presets/jarvis.md`), the first-install and upgrade path that a second run
    leaves unchanged; a CLAUDE.md it cannot read or write gets one line
    naming the path and the reason and exit code 1. `init` skips the preflight and the log
    setup. Each refuses with exit code 1
    when its preflight reports errors: the full preflight for a run, the write locations for the
    subcommands. After a reload the process replaces itself with the same command line. The log
    goes to `<data_dir>/logs/jarvis.log` at `logging.level`, rotated at 10 MB and kept for 7 files;
    a traceback carries no variable values. The override file is `--config` when given, else
    `config/local.yaml` in the project folder when it exists. `fetch-models` without names
    downloads the models the configuration needs; the optional models download by name. A start
    whose `DataFolder` steps are pending prints one line naming `jarvis init` and starts.
    """
    args = _parser().parse_args(argv)
    override = args.config or (LOCAL if LOCAL.exists() else None)
    config = JarvisConfig.load(DEFAULTS, override)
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
    if args.command == "init":
        path = args.claude_md.expanduser()
        preset = args.preset or config.paths.config_dir / "presets" / "jarvis.md"
        initializer = Initializer(
            config,
            path,
            preset,
            BUNDLED_PLUGIN,
            MacPermissions(config),
            lambda: _seed_for_init(config),
        )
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
        fetcher = ModelFetcher(config)
        print("\n".join(fetcher.listing(args.names or fetcher.required())))
        return 0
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
        fetcher = ModelFetcher(config)
        fetcher.fetch(args.names or fetcher.required())
        return 0
    if args.command == "memory-seed":
        return asyncio.run(_memory_seed(config))
    if pending := DataFolder(config).pending():
        print(f"jarvis: init steps pending ({', '.join(pending)}); run `uv run jarvis init`")
    app = JarvisApp(config, mode)
    code = asyncio.run(app.run())
    if code == RELOAD_CODE:
        logger.info("Reloading: {}", sys.orig_argv)
        logger.remove()
        sys.stdout.flush()
        os.execv(sys.executable, sys.orig_argv)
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


async def _seed_for_init(config: JarvisConfig) -> bool:
    _log_to(config)
    return await _write_seed(config)


async def _memory_seed(config: JarvisConfig) -> int:
    if not await _write_seed(config):
        print("jarvis: the memory file exists or the seed failed; see the log", file=sys.stderr)
        return 1
    print(f"jarvis: wrote {config.paths.data_dir / 'memory' / 'MEMORY.md'}")
    return 0


async def _write_seed(config: JarvisConfig) -> bool:
    paths = config.paths
    bus = EventBus(asyncio.get_running_loop())
    memory = MemoryStore(config, bus, Embedder(config.memory.embed_model, paths.models_dir))
    await memory.open()
    try:
        owner = OwnerName(memory.persons)
        await owner.load()
        prompts = PromptLibrary(
            paths.config_dir / "prompts", paths.data_dir / "run", owner, config.listen.name
        )
        gateway = ClaudeGateway(
            config.claude,
            config.budget,
            memory.runs,
            bus,
            config.usage,
            memory.kv,
            owner,
            prompts.file("usage_probe"),
            paths.data_dir / "run" / "probe",
            tool_log_chars=config.logging.tool_result_chars,
        )
        folder = MemoryFolder(
            paths.data_dir / "memory", config.owner_skills_dir, config.memory_file.max_chars
        )
        seed = MemorySeed(
            gateway,
            prompts,
            memory.turns,
            memory.kv,
            folder,
            config.memory_file,
            owner,
            config.listen.name,
            paths.data_dir / "jarvis.db",
        )
        return await seed.run()
    finally:
        await memory.close()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jarvis", description="A local voice assistant for your Mac."
    )
    parser.add_argument("--text", action="store_true", help="typed input, replies as text")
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
    commands.add_parser("memory-seed", help="write the first memory file from the old memories")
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
    init.add_argument(
        "--preset",
        type=Path,
        help="the character preset written to core.md; config/presets/jarvis.md when left out",
    )
    return parser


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
