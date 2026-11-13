from datetime import datetime
from zoneinfo import ZoneInfo

from jarvis.character.portrait_pass import PortraitPass
from tests.character.samples import reply
from tests.fakes.owner import owner

SENTENCES = ["I weigh evidence more.", "I speak less.", "I notice ambiguity."]


def first_sunday(config) -> tuple[float, str]:
    zone = None if config.time.timezone is None else ZoneInfo(config.time.timezone)
    local = datetime(2026, 11, 1, 12, tzinfo=zone)
    return local.timestamp(), f"{local:%Y-%m}"


async def test_the_portrait_asks_one_sonnet_query_and_closes_it(store, gateway, prompts, config):
    now, month = first_sunday(config)
    gateway.script("personality", reply({"sentences": SENTENCES}))
    portrait = PortraitPass(store, gateway, prompts, owner(), config, lambda: now)
    proposal = await portrait.run()
    assert proposal is not None
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"], opened["job_id"]) == (
        "personality",
        "medium",
        f"portrait-{month}",
    )
    assert opened["system_prompt"].name == "personality_portrait.md"
    assert opened["cwd"] == (config.paths.data_dir / "run" / "personality").resolve()
    assert opened["cwd"].is_dir()
    assert opened["max_budget_usd"] == config.character.portrait_budget_usd
    assert gateway.sessions[0].closed
    assert proposal.priority == 1
    assert "I weigh evidence more." in proposal.injection.lines[0]
    assert await store.kv.get("character.portrait_month") == month


async def test_portrait_pass_asks_with_todays_options(store, gateway, prompts, config):
    now, month = first_sunday(config)
    gateway.script("personality", reply({"sentences": SENTENCES}))
    await PortraitPass(store, gateway, prompts, owner(), config, lambda: now).run()
    run = config.paths.data_dir / "run"
    assert gateway.opens[0] == {
        "role": "personality",
        "effort": "medium",
        "job_id": "portrait-2026-11",
        "system_prompt": run / "prompts" / "personality_portrait.md",
        "cwd": run / "personality",
        "max_budget_usd": 1.0,
    }
    assert gateway.sessions[0].prompts == [
        "[Context]: This month's trait revisions and declines, then my most salient appraisals."
    ]


async def test_a_five_sentence_draft_reaches_the_injection_whole(store, gateway, prompts, config):
    now, _ = first_sunday(config)
    sentences = ["One.", "Two.", "Three.", "Four.", "Five."]
    gateway.script("personality", reply({"sentences": sentences}))
    portrait = PortraitPass(store, gateway, prompts, owner(), config, lambda: now)
    proposal = await portrait.run()
    assert proposal is not None
    assert "One. Two. Three. Four. Five." in proposal.injection.lines[0]
