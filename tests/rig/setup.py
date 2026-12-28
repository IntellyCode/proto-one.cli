"""The config a scenario runs on: the shipped defaults, short silences, folders under `tmp_path`."""

import json
from pathlib import Path

from jarvis.config import JarvisConfig
from tests.fakes.config_dir import config_dir
from tests.rig.seams import VOCABULARY


def scenario_config(base: JarvisConfig, tmp_path: Path) -> JarvisConfig:
    """Returns `base` pointed at scratch folders, with nothing of the owner's in reach."""
    for name in ("wiki", "registry", "projects"):
        (tmp_path / name).mkdir()
    vocabulary = tmp_path / "models" / VOCABULARY
    vocabulary.parent.mkdir(parents=True)
    vocabulary.write_text(json.dumps({"joint": {"vocabulary": ["<unk>", "▁the"]}}))
    return tuned(
        base,
        paths={
            "data_dir": tmp_path / "data",
            "models_dir": tmp_path / "models",
            "config_dir": config_dir(tmp_path),
            "wiki_dir": tmp_path / "wiki",
        },
        responder={"warm_at_start": False},
        sessions={
            "registry_dir": tmp_path / "registry",
            "projects_dir": tmp_path / "projects",
            "resync_s": 0.1,
            "debounce_s": 0.02,
        },
        listen={"wake_sound": None},
        tts={"pocket_volume_db": 0.0, "qwen_volume_db": 0.0},
        turns={
            "start_silence_s": 0.15,
            "commit_silence_s": 0.3,
            "transcript_lead_s": 0.05,
            "tick_ms": 20,
        },
    )


def tuned(config: JarvisConfig, **sections: dict) -> JarvisConfig:
    """Returns `config` with the named keys of each section replaced."""
    return config.model_copy(
        update={
            name: getattr(config, name).model_copy(update=values)
            for name, values in sections.items()
        }
    )
