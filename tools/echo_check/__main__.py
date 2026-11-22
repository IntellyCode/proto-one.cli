"""Record or analyse an echo check, with Jarvis stopped.

Run from the repository root:

    uv run python -m tools.echo_check [--analyse DIR]
"""

import argparse
import sys
import warnings
from datetime import datetime
from pathlib import Path

import objc

from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.people.speaker_embedder import MODEL_FILE as SPEAKER_MODEL
from tools.echo_check import EchoCheck
from tools.echo_check.empty_recording_error import EmptyRecordingError

PROJECT = Path(__file__).resolve().parents[2]
DEFAULTS = PROJECT / "config" / "jarvis.yaml"
LOCAL = PROJECT / "config" / "local.yaml"


def main(argv: list[str] | None = None) -> int:
    """Records an echo check into `<data_dir>/echo_check/<YYYYMMDD-HHMMSS>/` and prints its table.

    With `--analyse DIR` the session in `DIR` is analysed alone, its missing runs marked. A run
    that captures no audio prints one line and exits 1, the finished runs saved. The Parakeet
    and speaker models are required; the first missing one is named in one line and the exit
    code is 1.
    """
    parser = argparse.ArgumentParser(
        prog="echo_check", description="Record and analyse an echo check."
    )
    parser.add_argument("--analyse", type=Path, help="analyse the session in this folder only")
    parser.add_argument("--config", type=Path, help="an override config file")
    parser.add_argument("--data-dir", type=Path, help="the data folder")
    args = parser.parse_args(argv)
    warnings.filterwarnings("ignore", category=objc.ObjCPointerWarning)
    override = args.config or (LOCAL if LOCAL.exists() else None)
    config = JarvisConfig.load(DEFAULTS, override)
    if args.data_dir is not None:
        paths = PathsConfig.model_validate(
            config.paths.model_dump() | {"data_dir": args.data_dir.resolve()}
        )
        config = config.model_copy(update={"paths": paths})
    models = config.paths.models_dir
    needed = (models / PARAKEET_DIR, models / SPEAKER_MODEL)
    missing = [path for path in needed if not path.exists()]
    if missing:
        print(
            f"echo_check: {missing[0]} is missing; run `uv run jarvis fetch-models`",
            file=sys.stderr,
        )
        return 1
    check = EchoCheck(config)
    if args.analyse is not None:
        print(check.analyse(args.analyse.resolve()))
        return 0
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    try:
        print(check.record(config.paths.data_dir / "echo_check" / stamp))
    except EmptyRecordingError as error:
        print(f"echo_check: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
