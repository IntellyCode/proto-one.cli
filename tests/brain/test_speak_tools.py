import asyncio

from jarvis.brain.speak_tools import SpeakTools
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.speech_notice import SpeechNotice
from tests.fakes.owner import owner


def rig(unplayed):
    ledger = SpeechLedger()
    speak = SpeakTools(ledger, SpeechNotice(owner()), lambda: unplayed[0], 30.0)
    [definition] = speak.tools
    return ledger, definition.handler


def call(ledger: SpeechLedger, call_id: str, args: dict, quiet: bool = True) -> None:
    ledger.open(call_id, quiet)
    ledger.complete(call_id, args)


async def test_a_queued_line_answers_queued_with_its_id():
    ledger, handler = rig([0.0])
    call(ledger, "t-1", {"text": "Hello there."})
    result = await handler({"text": "Hello there."})
    assert result["content"][0]["text"] == "queued as S1"
    assert "is_error" not in result


async def test_a_held_line_answers_held_with_the_reason_and_waits_for_nothing():
    ledger, handler = rig([99.0])
    call(ledger, "t-1", {"text": "Hello there."}, quiet=False)
    result = await asyncio.wait_for(handler({"text": "Hello there."}), 1.0)
    assert result["content"][0]["text"] == (
        "held as S1: Alex is speaking, so you chose to hear Alex out first"
    )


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


async def test_a_repeat_of_an_unknown_id_answers_no_line_as_an_error():
    ledger, handler = rig([0.0])
    call(ledger, "t-1", {"repeat": "S9"})
    result = await handler({"repeat": "S9"})
    assert result["is_error"] is True
    assert result["content"][0]["text"] == "No line S9"


async def test_a_repeat_of_a_known_line_answers_queued_with_a_new_id():
    ledger, handler = rig([0.0])
    call(ledger, "t-1", {"text": "Once."})
    await handler({"text": "Once."})
    call(ledger, "t-2", {"repeat": "S1"})
    result = await handler({"repeat": "S1"})
    assert result["content"][0]["text"] == "queued as S2"


async def test_the_handler_waits_for_the_stream_to_complete_the_call():
    ledger, handler = rig([0.0])
    ledger.open("t-1", True)
    waiting = asyncio.create_task(handler({"text": "Soon."}))
    await asyncio.sleep(0.02)
    assert not waiting.done()
    ledger.complete("t-1", {"text": "Soon."})
    assert (await asyncio.wait_for(waiting, 1.0))["content"][0]["text"] == "queued as S1"


def test_the_tool_is_named_speak_and_takes_text_or_repeat():
    ledger = SpeechLedger()
    [definition] = SpeakTools(ledger, SpeechNotice(owner()), lambda: 0.0, 30.0).tools
    assert definition.name == "speak"
    assert set(definition.input_schema["properties"]) == {"text", "repeat"}
