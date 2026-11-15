from datetime import datetime
from zoneinfo import ZoneInfo

from jarvis.character.portrait_pass import PortraitPass
from tests.character.samples import reply
from tests.fakes.owner import owner


def first_sunday(config) -> tuple[float, str]:
    zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
    local = datetime(2026, 11, 1, 12, tzinfo=zone)
    return local.timestamp(), f"{local:%Y-%m}"


async def test_a_five_sentence_draft_reaches_the_injection_whole(store, gateway, prompts, config):
    now, _ = first_sunday(config)
    sentences = ["One.", "Two.", "Three.", "Four.", "Five."]
    gateway.script("personality", reply({"sentences": sentences}))
    portrait = PortraitPass(store, gateway, prompts, owner(), config, lambda: now)
    proposal = await portrait.run()
    assert proposal is not None
    assert "One. Two. Three. Four. Five." in proposal.injection.lines[0]
