import asyncio

from jarvis.brain.speak_tools import SpeakTools
from jarvis.brain.speech_ledger import SpeechLedger
from tests.fakes.served import served


def rig(unplayed):
    ledger = SpeechLedger()
    speak = SpeakTools(ledger, lambda: unplayed[0], 30.0)
    [definition] = served(speak.tools)
    return ledger, definition.handler


def call(ledger: SpeechLedger, call_id: str, args: dict) -> None:
    ledger.open(call_id)
    ledger.complete(call_id, args)


async def test_a_line_answers_queued_with_its_id():
    ledger, handler = rig([0.0])
    call(ledger, "t-1", {"text": "Hello there."})
    result = await handler({"text": "Hello there."})
    assert result["content"][0]["text"] == "queued as S1"
    assert "is_error" not in result


async def test_the_handler_waits_while_the_queue_is_over_its_cap_and_returns_when_it_drops():
    unplayed = [45.0]
    ledger, handler = rig(unplayed)
    call(ledger, "t-1", {"text": "A long paragraph."})
    waiting = asyncio.create_task(handler({"text": "A long paragraph."}))
    await asyncio.sleep(0.2)
    assert not waiting.done()
    unplayed[0] = 12.0
    result = await asyncio.wait_for(waiting, 1.0)
    assert result["content"][0]["text"] == "queued as S1"


async def test_a_call_without_text_answers_an_error():
    ledger, handler = rig([0.0])
    call(ledger, "t-1", {})
    result = await handler({})
    assert result["is_error"] is True
    assert result["content"][0]["text"] == "speak takes a text"


async def test_the_handler_waits_for_the_stream_to_complete_the_call():
    ledger, handler = rig([0.0])
    ledger.open("t-1")
    waiting = asyncio.create_task(handler({"text": "Soon."}))
    await asyncio.sleep(0.02)
    assert not waiting.done()
    ledger.complete("t-1", {"text": "Soon."})
    assert (await asyncio.wait_for(waiting, 1.0))["content"][0]["text"] == "queued as S1"


def test_the_tool_is_named_speak_and_takes_text():
    [definition] = served(SpeakTools(SpeechLedger(), lambda: 0.0, 30.0).tools)
    assert definition.name == "speak"
    assert set(definition.input_schema["properties"]) == {"text"}
