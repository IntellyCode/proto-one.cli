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
        "max_budget_usd": config.sleep.gist_budget_usd,
    }
    assert "{owner}" not in opened["system_prompt"].read_text()
    [message] = gateway.sessions[0].prompts
    assert f"[Memory]: Concept gist ambiguity: {frame.text}" in message
    assert "Authors: Knight, F.\nYear: 1921\nLevel: work" in message
    assert "Knight separated measurable risk" in message
    assert gateway.sessions[0].closed


async def test_gist_writer_asks_with_todays_options(
    writer: GistWriter, gateway, reader, tmp_path
):
    gateway.script("sleep_agent", reply(payload("Knight wrote in 1921.")))
    await writer.rewrite(draft(), reader.read(KNIGHT), ["It separates risk."], "sleep_agent")
    assert gateway.opens[0] == {
        "role": "sleep_agent",
        "effort": "low",
        "job_id": "AmbiguityWiki/wiki/sources/Knight (1921), Risk Uncertainty and Profit.md",
        "system_prompt": tmp_path / "run" / "prompts" / "gist_write.md",
        "cwd": tmp_path / "run" / "sleep_agent",
        "max_budget_usd": 1.0,
    }
    assert gateway.sessions[0].prompts == [
        "[Context]: A check against the page found this sentence of my gist unsupported: It "
        "separates risk.\n"
        '[Memory]: My gist: {"text":"Knight wrote the book in 1921. It separates risk from '
        'uncertainty.","cues":["risk","uncertainty","Knight"],"relation":"defines",'
        '"concept_slugs":["ambiguity"]}\n'
        "[Context]: Rewrite the gist so that every sentence states something the page says, "
        "keeping every supported sentence.\n"
        "[Context]: Page: AmbiguityWiki/wiki/sources/Knight (1921), Risk Uncertainty and "
        "Profit.md\nTitle: Risk, Uncertainty and Profit\nAuthors: Knight, F.\nYear: 1921\n"
        "Level: work\nLinks: ambiguity, risk\n\nPage text:\n# Knight\n\nKnight separated "
        "measurable risk from unmeasurable uncertainty. It bears on [[ambiguity]] and "
        "[[risk]].\n"
    ]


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
