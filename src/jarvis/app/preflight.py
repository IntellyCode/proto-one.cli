import os
from pathlib import Path
from typing import Literal

from huggingface_hub import constants

from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.turns.smart_turn_model import MODEL_FILE

RUN_DIRS = (
    "responder",
    "worker",
    "reflect",
    "escalation",
    "sleep",
    "sleep_agent",
    "sleep_light",
    "verifier",
    "lessons",
    "personality",
    "probe",
    "lexicon",
    "prompts",
)


class Preflight:
    """The environment checks that run before Jarvis starts.

    Errors: `ANTHROPIC_API_KEY` set in the environment (checked by name only), the wiki directory
    missing, a write location inside the read-only wiki or containing it, a symlink under the
    data or models directory resolving outside both, a hard-linked file there, the data
    directory unwritable, the Parakeet directory missing under `models_dir` (the lexicon reads its
    vocabulary in both modes), and in voice mode the Smart Turn file missing there.

    The walk for inner links covers the data and models directories. The Claude CLI's own
    directory and settings file and the Hugging Face and Pocket TTS caches are checked as
    locations. Worker and heartbeat sessions run with the wiki as working directory and
    read-only tools only.
    """

    def check(self, config: JarvisConfig, mode: Literal["voice", "text"]) -> list[str]:
        """Returns one line per problem found, empty when Jarvis can start in `mode`."""
        paths = config.paths
        errors = []
        if "ANTHROPIC_API_KEY" in os.environ:
            errors.append(
                "ANTHROPIC_API_KEY is set; unset it so Claude runs on the subscription login"
            )
        if not paths.wiki_dir.is_dir():
            errors.append(f"wiki directory {paths.wiki_dir} is missing")
        errors.extend(self.check_writes(config))
        data_dir = paths.data_dir.resolve()
        existing = next(path for path in (data_dir, *data_dir.parents) if path.exists())
        if not os.access(existing, os.W_OK):
            errors.append(f"data directory {paths.data_dir} is unwritable")
        weights = [paths.models_dir / PARAKEET_DIR]
        if mode == "voice":
            weights.append(paths.models_dir / MODEL_FILE)
        for path in weights:
            if not path.exists():
                errors.append(f"{path} is missing; run `jarvis fetch-models`")
        return errors

    def check_writes(self, config: JarvisConfig) -> list[str]:
        """Returns one line per write location that reaches the wiki or leaves Jarvis's tree.

        Each location of `write_locations`, existing or not, is resolved through its symlinks
        and compared with the wiki by filesystem identity, `(st_dev, st_ino)`, across its
        existing ancestors and the wiki's; a location inside the wiki or containing it is an
        error. A wiki directory that is absent is compared by resolved path name: a location
        equal to the configured wiki path, inside it, or containing it is an error. Every entry
        under the data and models directories is walked: a symlink is an error when it resolves
        outside both directories, and a regular file is an error when it has a second hard link.
        """
        paths = config.paths
        wiki = paths.wiki_dir
        errors = []
        for name, path in self.write_locations(config).items():
            if _inside(path, wiki):
                errors.append(f"{name} {path} lies inside the read-only wiki {wiki}")
            elif _contains(path, wiki):
                errors.append(f"{name} {path} contains the read-only wiki {wiki}")
        roots = (paths.data_dir, paths.models_dir)
        identities = {_identity(root) for root in roots if root.exists()}
        for root in roots:
            for directory, dirnames, filenames in os.walk(root):
                for entry in (*dirnames, *filenames):
                    path = Path(directory) / entry
                    if path.is_symlink():
                        if not identities & _ancestry(path):
                            errors.append(
                                f"symlink {path} resolves to {path.resolve()}, outside "
                                f"{paths.data_dir} and {paths.models_dir}"
                            )
                    elif path.is_file() and path.stat().st_nlink > 1:
                        errors.append(f"file {path} has a second hard link")
        return errors

    def write_locations(self, config: JarvisConfig) -> dict[str, Path]:
        """Returns every location Jarvis writes or runs a Claude session in, keyed by name.

        The locations are the data directory with the database file and its WAL journal, the
        backups, pause audio and personality directories, the traits file, the turn
        calibration file, the log directory with the log and native log files, the `run`
        directory and each of its `RUN_DIRS`, the models directory, the Hugging Face hub and
        xet caches and the Pocket TTS cache that the Pocket TTS model fills, the Claude login
        directory and the Claude settings file. The login directory is `claude.config_dir`,
        else `CLAUDE_CONFIG_DIR` from the environment, and the settings file is `.claude.json`
        inside it; with neither set they are `~/.claude` and `~/.claude.json`.
        """
        data_dir = config.paths.data_dir
        login = config.claude.config_dir or os.environ.get("CLAUDE_CONFIG_DIR")
        return {
            "data directory": data_dir,
            "database file": data_dir / "jarvis.db",
            "database WAL file": data_dir / "jarvis.db-wal",
            "database shared-memory file": data_dir / "jarvis.db-shm",
            "backups directory": data_dir / "backups",
            "pause audio directory": data_dir / "pause_audio",
            "personality directory": data_dir / "personality",
            "traits file": data_dir / "personality" / "traits.md",
            "turn calibration file": data_dir / "turn_calibration.json",
            "log directory": data_dir / "logs",
            "log file": data_dir / "logs" / "jarvis.log",
            "native log file": data_dir / "logs" / "native.log",
            "run directory": data_dir / "run",
            **{f"{name} run directory": data_dir / "run" / name for name in RUN_DIRS},
            "models directory": config.paths.models_dir,
            "Hugging Face cache directory": Path(constants.HF_HUB_CACHE),
            "Hugging Face xet cache directory": Path(constants.HF_XET_CACHE),
            "Pocket TTS cache directory": Path.home() / ".cache" / "pocket_tts",
            "Claude login directory": Path(login) if login else Path.home() / ".claude",
            "Claude settings file": Path(login, ".claude.json")
            if login
            else Path.home() / ".claude.json",
        }


def _inside(path: Path, wiki: Path) -> bool:
    if wiki.is_dir():
        return _identity(wiki) in _ancestry(path)
    real = path.resolve()
    return wiki.resolve() in (real, *real.parents)


def _contains(path: Path, wiki: Path) -> bool:
    real = path.resolve()
    if wiki.is_dir():
        return real.exists() and _identity(real) in _ancestry(wiki)
    return real in wiki.resolve().parents


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _ancestry(path: Path) -> set[tuple[int, int]]:
    real = path.resolve()
    return {_identity(ancestor) for ancestor in (real, *real.parents) if ancestor.exists()}
