import os
from pathlib import Path
from typing import Literal

from huggingface_hub import constants

from jarvis.app.claude_login import ClaudeLogin
from jarvis.app.model_fetcher import ModelFetcher
from jarvis.config import JarvisConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.machine.machine import Machine
from jarvis.personality.preset import preset_path

RUN_DIRS = ("responder", "policy", "summary", "probe", "prompts", "agents")


class Preflight:
    """The environment checks that run before Jarvis starts.

    Errors: `ANTHROPIC_API_KEY` set in the environment (checked by name only), the folder
    missing, the character preset `config/presets/<preset>.md` missing, the Claude Code CLI
    logged out, a symlink under the data or models directory resolving outside both, a
    hard-linked file there, the data directory unwritable, and in voice mode the missing weights
    an engine in use names (`Weights.missing`) and the voice of that engine: the Qwen voice's
    clip or words missing from `tts.voices_dir`, or a Pocket voice name outside Pocket TTS's own
    voice set. Voice mode on a computer without a recogniser answers the one line that names
    `--text`.

    `warnings` lists the settings Jarvis starts without, such as a missing `listen.wake_sound`
    file; they let the start go on.

    `write_locations` lists every place Jarvis writes or runs a Claude session, the Claude
    CLI's own directory and settings file and the Hugging Face and Pocket TTS caches
    included.
    """

    def check(
        self, config: JarvisConfig, mode: Literal["voice", "text"], machine: Machine
    ) -> list[str]:
        """Returns one line per problem found, empty when `machine` can start Jarvis in `mode`."""
        if mode == "voice" and machine.recognizer is None:
            return ["this computer has no speech recogniser; start Jarvis with `--text`"]
        paths = config.paths
        errors = []
        if "ANTHROPIC_API_KEY" in os.environ:
            errors.append(
                "ANTHROPIC_API_KEY is set; unset it so Claude runs on the subscription login"
            )
        if not paths.wiki_dir.is_dir():
            errors.append(
                f"the folder Jarvis reads, {paths.wiki_dir}, is missing; set paths.wiki_dir in "
                "config/local.yaml to a folder on this Mac"
            )
        preset = preset_path(paths.config_dir, config.personality.preset)
        if not preset.exists():
            errors.append(
                f"the character preset {preset} is missing; set personality.preset in "
                "config/local.yaml to a preset in config/presets"
            )
        if not ClaudeLogin().is_logged_in(config.claude.config_dir):
            errors.append("Claude is logged out; run `claude` in a terminal and log in")
        errors.extend(self.check_writes(config))
        data_dir = paths.data_dir.resolve()
        existing = next(path for path in (data_dir, *data_dir.parents) if path.exists())
        if not os.access(existing, os.W_OK):
            errors.append(f"data directory {paths.data_dir} is unwritable")
        if mode == "voice":
            errors.extend(
                weights.missing
                for weights in ModelFetcher(config, machine).weights
                if weights.missing is not None and not weights.folder.exists()
            )
            errors.extend(self.check_voice(config.tts))
        return errors

    def warnings(self, config: JarvisConfig) -> list[str]:
        """Returns one line per setting that Jarvis starts without, empty when none applies."""
        sound = config.listen.wake_sound
        if sound is not None and not sound.is_file():
            return [f"listen.wake_sound {sound} is missing; Jarvis starts without the on cue"]
        return []

    def check_voice(self, tts: TtsConfig) -> list[str]:
        """Returns one line when the engine's voice is missing, empty when it is present.

        The Qwen engine's voice is the clip and the words of `tts.qwen_voice` in
        `tts.voices_dir`; Pocket's voice is a name of Pocket TTS's own voice set.
        """
        if tts.engine == "qwen":
            clip = tts.voices_dir / f"{tts.qwen_voice}.wav"
            words = tts.voices_dir / f"{tts.qwen_voice}.txt"
            if clip.is_file() and words.is_file():
                return []
            names = ", ".join(sorted(path.stem for path in tts.voices_dir.glob("*.wav")))
            return [
                f"the Qwen voice {tts.qwen_voice!r} is missing: the check looked for "
                f"{clip.name} and {words.name} in {tts.voices_dir}, which holds the voices "
                f"{names or 'none yet'}"
            ]
        from pocket_tts.utils.utils import _ORIGINS_OF_PREDEFINED_VOICES

        if tts.voice in _ORIGINS_OF_PREDEFINED_VOICES:
            return []
        names = ", ".join(sorted(_ORIGINS_OF_PREDEFINED_VOICES))
        return [
            f"the Pocket voice {tts.voice!r} is missing from Pocket TTS's own voice set, where "
            f"the check looked; its voices are {names}"
        ]

    def check_writes(self, config: JarvisConfig) -> list[str]:
        """Returns one line per link under the data and models directories that leaves them.

        Every entry under the data and models directories is walked: a symlink is an error when
        it resolves outside both directories, and a regular file is an error when it has a
        second hard link.
        """
        paths = config.paths
        errors = []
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
        backups, memory, audio dump, personality, show, artifacts and agents directories, the traits
        file, the agents file, the log directory with the log, debug and native log files, the `run`
        directory and each of its `RUN_DIRS`, the models directory, the Hugging Face hub and xet
        caches and the Pocket TTS cache that the Pocket TTS model fills, the Claude login directory
        and the Claude settings file. The login directory is `claude.config_dir`, else
        `CLAUDE_CONFIG_DIR` from the environment, and the settings file is `.claude.json` inside it;
        with neither set they are `~/.claude` and `~/.claude.json`.
        """
        data_dir = config.paths.data_dir
        login = config.claude.config_dir or os.environ.get("CLAUDE_CONFIG_DIR")
        return {
            "data directory": data_dir,
            "database file": data_dir / "jarvis.db",
            "database WAL file": data_dir / "jarvis.db-wal",
            "database shared-memory file": data_dir / "jarvis.db-shm",
            "backups directory": data_dir / "backups",
            "memory directory": data_dir / "memory",
            "echo dumps directory": data_dir / "echo_dumps",
            "utterance dumps directory": data_dir / "utterance_dumps",
            "workspace directory": config.paths.workspace_dir,
            "personality directory": data_dir / "personality",
            "traits file": data_dir / "personality" / "traits.md",
            "agents directory": data_dir / "agents",
            "agents file": data_dir / "agents" / "agents.json",
            "show directory": data_dir / "show",
            "artifacts directory": data_dir / "artifacts",
            "log directory": data_dir / "logs",
            "log file": data_dir / "logs" / "jarvis.log",
            "native log file": data_dir / "logs" / "native.log",
            "debug log file": data_dir / "logs" / "debug.log",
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


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _ancestry(path: Path) -> set[tuple[int, int]]:
    real = path.resolve()
    return {_identity(ancestor) for ancestor in (real, *real.parents) if ancestor.exists()}
