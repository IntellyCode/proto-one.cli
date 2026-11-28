from pathlib import Path

from jarvis.brain.body_facts import BodyFacts
from jarvis.config import JarvisConfig

CONFIG_DIR = Path(__file__).parents[2] / "config"
CONFIG = JarvisConfig.load(CONFIG_DIR / "jarvis.yaml")


def test_the_body_names_each_part_from_config():
    automation = CONFIG.automation.model_copy(update={"safari": False})
    body = BodyFacts(CONFIG.model_copy(update={"automation": automation})).body()
    assert body.startswith("## My body\nI think here, on this computer, at medium effort.")
    for part in ("Parakeet", "Pocket TTS voice stuart_bell"):
        assert part in body
    for name in ("Claude", "Opus", "Sonnet", "Haiku"):
        assert name not in body
    assert "I read files myself." in body


def test_the_body_ends_with_the_send_line_when_a_sending_area_is_on():
    automation = CONFIG.automation.model_copy(update={"mail": True, "safari": True})
    body = BodyFacts(CONFIG.model_copy(update={"automation": automation})).body()
    assert body.endswith("A send waits for your yes to my read-back.")



def test_the_workspace_sentence_follows_auto_permissions():
    def home(permissions: str) -> str:
        claude = CONFIG.claude.model_copy(update={"permissions": permissions})
        return BodyFacts(CONFIG.model_copy(update={"claude": claude})).home()

    assert f"I keep what I make in my workspace, {CONFIG.paths.workspace_dir}." in home("auto")
    assert "workspace" not in home("safe")
