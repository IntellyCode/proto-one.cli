import os
from pathlib import Path
from typing import Literal

from jarvis.app.claude_login import ClaudeLogin
from jarvis.app.model_fetcher import ModelFetcher
from jarvis.config import JarvisConfig
from jarvis.config.tts_config import TtsConfig
from jarvis.machine.machine import Machine
from jarvis.personality.preset import preset_path


class Preflight:
    """The environment checks that run before Jarvis starts.

    Transcription by itself answers one line per missing piece: the key, the recogniser, the
    global keys, the typer, the recogniser's weights, the Accessibility permission, and the
    `check_writes` lines.

    Errors of voice and text mode: `ANTHROPIC_API_KEY` set in the environment (checked by name
    only), the folder missing, the character preset `config/presets/<preset>.md` missing, the Claude
    Code CLI logged out, a symlink under the data or models directory resolving outside both, a
    hard-linked file there, the data directory unwritable, and in voice mode the missing weights an
    engine in use names (`Weights.missing`) and the voice of that engine: the Qwen voice's clip or
    words missing from `tts.voices_dir`, or a Pocket voice name outside Pocket TTS's own voice set.
    Voice mode on a computer without a recogniser answers the one line that names `--text`.

    `warnings` lists the settings Jarvis starts without, such as a missing `listen.wake_sound`
    file; they let the start go on.
    """

    def check(
        self,
        config: JarvisConfig,
        mode: Literal["voice", "text", "transcription"],
        machine: Machine,
    ) -> list[str]:
        """Returns one line per problem found, empty when `machine` can start Jarvis in `mode`."""
        if mode == "transcription":
            return self._check_transcription(config, machine)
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

    def _check_transcription(self, config: JarvisConfig, machine: Machine) -> list[str]:
        errors = []
        if "transcribe" not in (config.ui.global_keys or {}):
            errors.append(
                "no transcription key is set; add `transcribe: ctrl+cmd+z` under ui.global_keys "
                "in config/local.yaml"
            )
        recognizer = machine.recognizer
        if recognizer is None:
            errors.append("this computer has no speech recogniser; transcription needs one")
        elif not recognizer.weights.folder.exists():
            errors.append(recognizer.weights.missing)
        if machine.keys is None:
            errors.append("this computer has no global keys; transcription needs them")
        if machine.typer is None:
            errors.append("this computer has no typer to paste with; transcription needs one")
        elif (
            machine.permissions is not None
            and machine.permissions.check().get("Accessibility") is False
        ):
            errors.append(
                "Accessibility is off for this terminal; turn it on in System Settings, "
                "Privacy & Security, Accessibility"
            )
        return errors + self.check_writes(config)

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


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _ancestry(path: Path) -> set[tuple[int, int]]:
    real = path.resolve()
    return {_identity(ancestor) for ancestor in (real, *real.parents) if ancestor.exists()}
