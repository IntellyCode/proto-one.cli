from jarvis.contracts import Memory
from jarvis.sleep.gist_writer import GistWriter
from tests.sleep.gist_samples import AMBIGUITY, KNIGHT, draft, payload, stored_gist
from tests.sleep.samples import reply


async def concept(store, reader) -> Memory:
    [gist] = await store.memories.get([await stored_gist(store, reader.read(AMBIGUITY))])
    return gist


async def test_write_sends_the_page_and_its_concept_gists_to_sonnet_low(
    writer: GistWriter, gateway, store, reader, config
):
    gateway.script("sleep_light", reply(payload()))
    frame = await concept(store, reader)
    page = reader.read(KNIGHT)
    assert await writer.write(page, [frame], "sleep_light") == draft()
    [opened] = gateway.opens
    run = config.paths.data_dir / "run"
    assert opened == {
        "role": "sleep_light",
        "effort": "low",
        "job_id": KNIGHT,
        "system_prompt": (run / "prompts" / "gist_write.md").absolute(),
        "cwd": (run / "sleep_light").absolute(),
        "max_turns": 1,
        "max_budget_usd": config.sleep.gist_budget_usd,
    }
    assert "{owner}" not in opened["system_prompt"].read_text()
    [message] = gateway.sessions[0].prompts
    assert f"[Memory]: Concept gist ambiguity: {frame.text}" in message
    assert "Authors: Knight, F.\nYear: 1921\nLevel: work" in message
    assert "Knight separated measurable risk" in message
    assert gateway.sessions[0].closed


async def test_rewrite_names_the_failing_sentences(writer: GistWriter, gateway, reader):
    gateway.script("sleep_agent", reply(payload("Knight wrote in 1921.")))
    page = reader.read(KNIGHT)
    rewritten = await writer.rewrite(draft(), page, ["It separates risk."], "sleep_agent")
    assert rewritten.text == "Knight wrote in 1921."
    [message] = gateway.sessions[0].prompts
    assert "[Context]: A check against the page found this sentence of my gist unsupported: It" in (
        message
    )
    assert draft().model_dump_json() in message
    assert gateway.opens[0]["system_prompt"].name == "gist_write.md"


async def test_revise_runs_at_medium_on_the_revise_prompt(writer: GistWriter, gateway, store,
                                                          reader):
    gateway.script("sleep_agent", reply(payload(relation=None)))
    frame = await concept(store, reader)
    work = frame.model_copy(update={"attrs": {**frame.attrs, "title": "Knight"}})
    await writer.revise(frame, reader.read(AMBIGUITY), [work], "sleep_agent")
    [opened] = gateway.opens
    assert (opened["effort"], opened["system_prompt"].name) == ("medium", "gist_revise.md")
    [message] = gateway.sessions[0].prompts
    assert "Work gist Knight, new or revised since the concept gist was last revised: " in message
    assert frame.text in message
    assert "Level: concept" in message
