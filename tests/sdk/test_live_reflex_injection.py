import pytest

from jarvis.brain.responder_session import SPEAK_TOOL, injected_call
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.tool_call import ToolCall
from tests.sdk.test_live_speak_contract import entries, open_session

SYSTEM = (
    "You speak to Alex only by calling the speak tool, one short paragraph per call. Text outside "
    "the tool is silent. A speak call that already sits in the conversation has been heard by "
    "Alex; say only what the conversation still lacks."
)
OWNER = "[Person: Alex]: Good morning, Jarvis. What is two plus two?"
OPENER = "Good morning, Alex."
CALL_ID = "toolu_reflexcontract0000000001"


def blocks(entry: dict) -> list[dict]:
    content = entry["message"]["content"]
    return content if isinstance(content, list) else [{"type": "text", "text": content}]


@pytest.mark.sdk
async def test_an_injected_opener_lands_between_the_owner_line_and_the_models_turn(tmp_path):
    session, calls, cwd, session_id = await open_session(tmp_path, "haiku", SYSTEM)
    lines = injected_call(CALL_ID, OPENER, "S1")
    try:
        messages = [message async for message in session.ask(OWNER, lines)]
        stored = entries(cwd, session_id)
    finally:
        await session.close()
        SessionFiles(cwd).delete(session_id)
    conversation = [entry for entry in stored if entry.get("type") in ("user", "assistant")]
    kinds = [(entry["type"], [block["type"] for block in blocks(entry)]) for entry in conversation]
    assert kinds[:3] == [
        ("user", ["text"]),
        ("assistant", ["tool_use"]),
        ("user", ["tool_result"]),
    ], kinds
    owner_line, call, result = conversation[:3]
    assert OWNER in blocks(owner_line)[0]["text"]
    assert blocks(call)[0]["id"] == CALL_ID == blocks(result)[0]["tool_use_id"]
    assert blocks(call)[0]["name"] == SPEAK_TOOL
    assert blocks(result)[0]["content"] == "queued as S1"
    assert len(conversation) > 3, "the model's turn never started on the tool result"
    assert conversation[3]["type"] == "assistant"
    assert isinstance(messages[-1], RunResult) and not messages[-1].is_error
    said = " ".join(
        [call["text"] for call in calls]
        + [message.text for message in messages if isinstance(message, TextDelta)]
        + [
            message.input.get("text", "")
            for message in messages
            if isinstance(message, ToolCall) and message.id != CALL_ID
        ]
    )
    assert "good morning" not in said.lower(), said
