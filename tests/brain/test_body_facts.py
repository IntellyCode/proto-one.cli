import re
from pathlib import Path

import pytest

from jarvis.brain.body_facts import BodyFacts
from jarvis.config import JarvisConfig

CONFIG_DIR = Path(__file__).parents[2] / "config"
CONFIG = JarvisConfig.load(CONFIG_DIR / "jarvis.yaml")
DEPLOYMENT = re.compile(
    r"AmbiguityWiki|PoliticalRiskWiki|ResearchWikis|political risk|ambiguity|ellsberg|knight",
    re.I,
)


def test_the_body_names_each_part_from_config():
    body = BodyFacts(CONFIG).body()
    assert body.startswith("## My body\nI think here, on this computer, at medium effort.")
    for part in ("Parakeet", "Pocket TTS voice stuart_bell"):
        assert part in body
    for name in ("Claude", "Opus", "Sonnet", "Haiku"):
        assert name not in body
    assert "nomic-embed-text-v1.5" in body
    assert body.endswith("The camera is off.")


def test_where_i_live_names_the_folder():
    paths = CONFIG.paths
    assert BodyFacts(CONFIG).home() == (
        f"## Where I live\nMy folder is {paths.wiki_dir}. I read anything in it myself, and my "
        "background tasks write in it where I am asked to."
    )


def test_body_says_tasks_write():
    body = BodyFacts(CONFIG).body()
    assert "I read files myself, and writing and editing are work my background tasks do." in body


def test_the_qwen_engine_is_named_qwen3_tts():
    tts = CONFIG.tts.model_copy(update={"engine": "qwen"})
    body = BodyFacts(CONFIG.model_copy(update={"tts": tts})).body()
    assert "Qwen3-TTS voice stuart_bell" in body


@pytest.mark.parametrize("name", ["responder", "worker"])
def test_the_voice_prompts_name_no_deployment(name):
    assert DEPLOYMENT.search((CONFIG_DIR / "prompts" / f"{name}.md").read_text()) is None
