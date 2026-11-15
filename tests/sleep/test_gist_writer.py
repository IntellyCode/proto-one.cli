from jarvis.sleep.gist_writer import GistWriter
from tests.sleep.gist_samples import KNIGHT, draft, payload
from tests.sleep.samples import reply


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
