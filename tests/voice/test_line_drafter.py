import asyncio
from pathlib import Path

import pytest

from jarvis.contracts import Heard
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.voice.line_drafter import LineDrafter, covers
from jarvis.voice.voice_session import VoiceSession
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold
from tests.turns.fakes import heard
from tests.voice.fakes import READER
from tests.voice.test_voice_session import CONFIG, Summarizer

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
TEXT = "What did Ellsberg show?"
HEARD = heard(TEXT)
LINE = "Right, Ellsberg and the urns."


async def style() -> str:
    return "- I say actually when I change course."


async def spin(condition, limit: int = 1000):
    """Yields to the loop until `condition` holds, within `limit` turns."""
    for _ in range(limit):
        if condition():
            return
        await asyncio.sleep(0)


async def make(tmp_path: Path, *asks) -> tuple[LineDrafter, VoiceSession, FakeClaudeGateway]:
    gateway = FakeClaudeGateway()
    gateway.script("voice", *asks)
    prompt = tmp_path / "voice.md"
    prompt.write_text("You are Jarvis's voice.\n")
    session = VoiceSession(gateway, CONFIG, prompt, tmp_path / "voice", style, Summarizer())
    await session.start()
    return LineDrafter(session, style, READER), session, gateway


async def finished(line_drafter: LineDrafter):
    """Waits until the running draft has its line."""
    await spin(lambda: line_drafter._draft.done())


def history(session: VoiceSession) -> list[str]:
    return list(session._handover.lines)


async def test_a_draft_asks_the_voice_session_for_the_first_line(tmp_path):
    line_drafter, session, gateway = await make(tmp_path, [TextDelta(text=LINE), RESULT])
    line_drafter.draft(HEARD, ["Earlier."])
    reply = await line_drafter.take(HEARD)
    await session.close()
    assert reply is not None and reply.text == LINE
    assert len(gateway.opens) == 1
    (prompt,) = gateway.sessions[0].prompts
    assert "[Said aloud]: Earlier.\n[Person: Denis]: What did Ellsberg show?\n[Intent]" in prompt
    assert f"[Said aloud]: {LINE}" not in history(session)


async def test_a_draft_renders_one_line_per_speaker(tmp_path):
    line_drafter, session, gateway = await make(tmp_path, [TextDelta(text=LINE), RESULT])
    two = Heard(
        runs=[
            *heard("Did you read it?", "Denis").runs,
            *heard("Not yet.", "Guest 2", None).runs,
        ]
    )
    line_drafter.draft(two, [])
    assert await line_drafter.take(two) is not None
    await session.close()
    prompt = gateway.sessions[0].prompts[0]
    assert "[Person: Denis]: Did you read it?\n[Guest 2]: Not yet." in prompt


async def test_a_discarded_draft_opens_the_next_query_with_an_unspoken_line(tmp_path):
    line_drafter, session, gateway = await make(
        tmp_path, [TextDelta(text=LINE), RESULT], [TextDelta(text="Next."), RESULT]
    )
    line_drafter.draft(HEARD, [])
    await finished(line_drafter)
    line_drafter.discard()
    assert await session.word("[Person: Denis]: And then?") == "Next."
    await session.close()
    assert gateway.sessions[0].prompts[1] == f"[Unspoken]: {LINE}\n[Person: Denis]: And then?"
    assert f"[Unspoken]: {LINE}" in history(session)
    await asyncio.sleep(0)
    assert session._discarded == []


async def test_an_unspoken_line_reaches_one_query_only(tmp_path):
    line_drafter, session, gateway = await make(
        tmp_path,
        [TextDelta(text=LINE), RESULT],
        [TextDelta(text="One."), RESULT],
        [TextDelta(text="Two."), RESULT],
    )
    line_drafter.draft(HEARD, [])
    await finished(line_drafter)
    line_drafter.discard()
    await session.word("first")
    await session.word("second")
    await session.close()
    assert gateway.sessions[0].prompts[2] == "second"


async def test_a_redraft_turns_the_completed_draft_into_an_unspoken_line(tmp_path):
    line_drafter, session, gateway = await make(
        tmp_path, [TextDelta(text=LINE), RESULT], [TextDelta(text="Again."), RESULT]
    )
    line_drafter.draft(heard("What did"), [])
    await finished(line_drafter)
    line_drafter.draft(HEARD, [])
    reply = await line_drafter.take(HEARD)
    await session.close()
    assert reply is not None and reply.text == "Again."
    assert gateway.sessions[0].prompts[1].startswith(f"[Unspoken]: {LINE}\n")


async def test_a_draft_still_being_worded_when_discarded_leaves_no_unspoken_line(tmp_path):
    line_drafter, session, gateway = await make(tmp_path, [Hold(interval_s=0)])
    line_drafter.draft(HEARD, [])
    await spin(lambda: bool(gateway.sessions[0].prompts))
    line_drafter.discard()
    await line_drafter.close()
    await session.close()
    assert session._discarded == []


async def test_a_draft_whose_words_fall_short_is_discarded_at_take(tmp_path):
    line_drafter, session, gateway = await make(
        tmp_path, [TextDelta(text=LINE), RESULT], [TextDelta(text="Fresh."), RESULT]
    )
    line_drafter.draft(heard("What did"), [])
    await finished(line_drafter)
    assert await line_drafter.take(HEARD) is None
    await session.word("[Person: Denis]: What did Ellsberg show?")
    await session.close()
    assert gateway.sessions[0].prompts[1].startswith(f"[Unspoken]: {LINE}\n")


async def test_a_discarded_draft_leaves_nothing_to_take(tmp_path):
    line_drafter, session, _ = await make(tmp_path, [TextDelta(text=LINE), RESULT])
    line_drafter.draft(HEARD, [])
    await finished(line_drafter)
    line_drafter.discard()
    assert await line_drafter.take(HEARD) is None
    await session.close()


async def test_a_nothing_draft_is_a_nothing_reply_and_queues_no_unspoken_line(tmp_path):
    line_drafter, session, _ = await make(tmp_path, [TextDelta(text="<|nothing|>"), RESULT])
    line_drafter.draft(HEARD, [])
    reply = await line_drafter.take(HEARD)
    line_drafter.discard()
    await session.close()
    assert reply is not None and reply.nothing and reply.text == ""
    assert session._discarded == []


async def test_a_voice_session_refused_by_the_usage_gate_gives_no_line(tmp_path):
    line_drafter, session, gateway = await make(tmp_path, [TextDelta(text=LINE), RESULT])
    gateway.available = False
    line_drafter.draft(HEARD, [])
    assert await line_drafter.take(HEARD) is None
    await session.close()
    assert gateway.sessions[0].prompts == []


@pytest.mark.parametrize(
    ("source", "heard", "covered"),
    [
        ("What did Ellsberg show?", "what did ellsberg show", True),
        ("What did Ellsberg show, then", "What did Ellsberg show?", True),
        ("What did", "What did Ellsberg show?", False),
        ("What did Gilboa show?", "What did Ellsberg show?", False),
    ],
)
def test_the_source_words_cover_the_committed_words(source, heard, covered):
    assert covers(source, heard) is covered
