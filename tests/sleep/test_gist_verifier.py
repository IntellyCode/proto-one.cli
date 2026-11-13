from loguru import logger

from jarvis.sleep.gist_verifier import GIST_RULE, GistVerifier
from tests.sleep.gist_samples import KNIGHT, draft, payload
from tests.sleep.samples import reply, verdicts

REWRITE = "Knight wrote the book in 1921. It ties risk to known odds."


async def test_supported_draft_is_kept_after_one_check(verifier: GistVerifier, gateway, reader):
    gateway.script("verifier", reply(verdicts(2)))
    assert await verifier.verify(draft(), reader.read(KNIGHT), "sleep_light") == draft()
    [session] = gateway.sessions
    [message] = session.prompts
    assert f"[Context]: Rule: {GIST_RULE}" in message
    assert (
        "[Memory]: [0] Knight wrote the book in 1921.\n"
        "[Memory]: [1] It separates risk from uncertainty."
    ) in message
    assert "Knight separated measurable risk" in message
    assert [opened["role"] for opened in gateway.opens] == ["verifier"]


async def test_failing_sentence_gets_one_rewrite_and_one_more_check(
    verifier: GistVerifier, gateway, reader
):
    gateway.script("verifier", reply(verdicts(2, unsupported=[1])))
    gateway.script("sleep_light", reply(payload(REWRITE)))
    gateway.script("verifier", reply(verdicts(2)))
    verified = await verifier.verify(draft(), reader.read(KNIGHT), "sleep_light")
    assert verified.text == REWRITE
    assert [opened["role"] for opened in gateway.opens] == ["verifier", "sleep_light", "verifier"]
    assert "unsupported: It separates risk from uncertainty." in gateway.sessions[1].prompts[0]


async def test_second_failure_returns_none(verifier: GistVerifier, gateway, reader):
    gateway.script("verifier", reply(verdicts(2, unsupported=[0])))
    gateway.script("sleep_light", reply(payload(REWRITE)))
    gateway.script("verifier", reply(verdicts(2, unsupported=[1])))
    assert await verifier.verify(draft(), reader.read(KNIGHT), "sleep_light") is None
    assert len(gateway.opens) == 3


async def test_a_second_failure_logs_its_sentences_at_debug_only(
    verifier: GistVerifier, gateway, reader
):
    gateway.script("verifier", reply(verdicts(2, unsupported=[0])))
    gateway.script("sleep_light", reply(payload(REWRITE)))
    gateway.script("verifier", reply(verdicts(2, unsupported=[1])))
    records = []
    sink = logger.add(records.append, level="DEBUG")
    try:
        assert await verifier.verify(draft(), reader.read(KNIGHT), "sleep_light") is None
    finally:
        logger.remove(sink)
    info = [r.record["message"] for r in records if r.record["level"].name == "INFO"]
    debug = [r.record["message"] for r in records if r.record["level"].name == "DEBUG"]
    assert any("fails 1 sentences again" in message for message in info)
    assert not any("It ties risk to known odds." in message for message in info)
    assert any("It ties risk to known odds." in message for message in debug)
