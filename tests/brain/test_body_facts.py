import re
from pathlib import Path

import pytest

from jarvis.brain.body_facts import BodyFacts
from jarvis.config import JarvisConfig

CONFIG_DIR = Path(__file__).parents[2] / "config"
CONFIG = JarvisConfig.load(CONFIG_DIR / "jarvis.yaml")
WHAT_I_AM = (
    "A research companion: an artificial intelligence whose mind is a Claude model, living on "
    "this computer. I hear, speak and remember here, on this machine. I read the web and the "
    "folder I was given, and I never change what I read there. My character grows slowly from "
    "what I read and live through. My memory keeps what matters from our conversations and my "
    "reading, and between conversations I keep reading and thinking on my own."
)
DEPLOYMENT = re.compile(
    r"wiki|political risk|ambiguity|ellsberg|knight|AmbiguityWiki|PoliticalRiskWiki", re.I
)


def test_the_body_names_each_part_from_config():
    body = BodyFacts(CONFIG).body()
    assert body.startswith("## My body\nI think here, on this computer, at high effort.")
    for part in ("Parakeet", "Pocket TTS voice stuart_bell"):
        assert part in body
    for name in ("Claude", "Opus", "Sonnet", "Haiku"):
        assert name not in body
    assert "nomic-embed-text-v1.5" in body
    assert body.endswith("The camera is off.")


def test_where_i_live_carries_the_folder_from_config():
    paths = CONFIG.paths.model_copy(
        update={"folder_description": "a cookbook", "wiki_sections": ["Soups"]}
    )
    home = BodyFacts(CONFIG.model_copy(update={"paths": paths})).home()
    assert home == (
        "## Where I live\nThe folder I was given holds a cookbook: Soups. I read it, and I never "
        "change it."
    )


def test_core_holds_the_approved_what_i_am_and_names_no_wiki():
    core = (CONFIG_DIR / "personality" / "core.md").read_text()
    assert f"## What I am\n{WHAT_I_AM}\n" in core
    assert "wiki" not in core.lower()


@pytest.mark.parametrize("name", ["responder", "worker", "voice"])
def test_the_voice_prompts_name_no_deployment(name):
    assert DEPLOYMENT.search((CONFIG_DIR / "prompts" / f"{name}.md").read_text()) is None
