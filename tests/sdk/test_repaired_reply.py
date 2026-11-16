import pytest
from loguru import logger
from pydantic import BaseModel

from jarvis.sdk.repaired_reply import RepairedReply
from tests.fakes.fake_sdk_session import FakeSdkSession
from tests.sleep.samples import reply


class Answer(BaseModel):
    """A reply with two required fields."""

    speech: str
    sources: list[str]


async def test_a_valid_reply_parses_without_a_repair_query():
    session = FakeSdkSession([])
    answer, cost = await RepairedReply.parse(session, '{"speech": "Yes.", "sources": []}', Answer)
    assert (answer, cost, session.prompts) == (Answer(speech="Yes.", sources=[]), None, [])


async def test_an_invalid_reply_is_logged_and_repaired_once_with_its_error():
    session = FakeSdkSession([reply({"speech": "Yes.", "sources": ["a.md"]}, cost_usd=0.02)])
    warnings: list[str] = []
    sink = logger.add(warnings.append, level="WARNING", format="{message}")
    try:
        answer, cost = await RepairedReply.parse(session, '{"speech": "Yes."}', Answer)
    finally:
        logger.remove(sink)
    assert (answer, cost) == (Answer(speech="Yes.", sources=["a.md"]), 0.02)
    [prompt] = session.prompts
    assert "sources" in prompt and "Field required" in prompt
    assert any('{"speech": "Yes."}' in warning for warning in warnings)


async def test_a_second_invalid_reply_raises():
    session = FakeSdkSession([reply({"speech": "Yes."})])
    with pytest.raises(ValueError):
        await RepairedReply.parse(session, '{"speech": "Yes."}', Answer)
    assert len(session.prompts) == 1
