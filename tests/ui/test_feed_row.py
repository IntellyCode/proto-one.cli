import pytest

from jarvis.contracts import WorkerStream
from jarvis.ui.feed_row import FeedRow
from tests.contracts.samples import TS


def entry(kind: str, text: str) -> WorkerStream:
    return WorkerStream(ts=TS, task_id="K-1", core="Core 1", seq=1, kind=kind, text=text)


REPLY = '{"speech": "It is due Friday.", "detail": "x", "sources": [], "confidence": 0.9}'


@pytest.mark.parametrize("text", [REPLY, f"```json\n{REPLY}\n```"])
def test_a_json_reply_shows_its_speech(text: str):
    assert FeedRow.of(entry("text", text)) == FeedRow("Jarvis", "It is due Friday.")


def test_a_reply_in_plain_text_shows_whole():
    assert FeedRow.of(entry("text", "Nothing found.")) == FeedRow("Jarvis", "Nothing found.")


def test_a_json_reply_without_speech_has_no_row():
    assert FeedRow.of(entry("text", '{"detail": "x"}')) is None


def test_a_sub_agent_launch_shows_its_description_in_grey():
    assert FeedRow.of(entry("agent", "check the dates")) == FeedRow(
        "", "Agent · check the dates", dim=True
    )


def test_a_tool_call_shows_its_short_name_in_grey():
    row = FeedRow.of(entry("call", 'mcp__jarvis__search_wiki {"query": "grant"}'))
    assert row == FeedRow("", "search_wiki", dim=True)
    assert FeedRow.of(entry("call", "Read /grant.md")) == FeedRow("", "Read", dim=True)


def test_a_relayed_message_shows_without_the_lead_tag():
    assert FeedRow.of(entry("prompt", "[Lead] Use the 2024 figures.")) == FeedRow(
        "Jarvis", "Use the 2024 figures."
    )


def test_a_tool_result_has_no_row():
    assert FeedRow.of(entry("result", "Read: lots of text")) is None
