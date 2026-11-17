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
    assert "nomic-embed-text-v1.5" in body
    assert body.endswith("The camera is off.")


def test_the_body_names_the_mac_areas_switched_on():
    automation = CONFIG.automation.model_copy(
        update={
            "calendar": True,
            "mail": True,
            "music": True,
            "spotify": True,
            "chrome": True,
            "safari": True,
            "books": True,
        }
    )
    body = BodyFacts(CONFIG.model_copy(update={"automation": automation})).body()
    assert (
        "I reach your calendar and reminders, your mail, Apple Music, and Spotify through my "
        "own tools and my background tasks."
    ) in body
    assert "My background tasks browse in your own Safari and Chrome." in body
    assert "My background tasks read your Apple Books library" in body
    assert body.endswith("A send or a delete waits for your yes to my read-back.")


def test_the_body_names_the_screen_when_it_is_on():
    automation = CONFIG.automation.model_copy(update={"screen": True})
    body = BodyFacts(CONFIG.model_copy(update={"automation": automation})).body()
    assert "your screen when you point me to it" in body
