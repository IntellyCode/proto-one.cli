import asyncio
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.voice import rolling_handover
from jarvis.voice.voice_session import BudgetSpentError, VoiceSession
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail

BASE_PROMPT = "You are Jarvis's voice.\n"
STYLE = "- I say actually when I change course."
CONFIG = VoiceConfig(
    effort="low",
    thinking="disabled",
    max_turns=1,
    max_budget_usd=2.0,
    style_items=2,
    retries=2,
    retry_backoff_s=0.0,
    connection_line=["The connection dropped, Denis."],
    spoken_record_enabled=True,
    enabled=True,
    aside_gap_s=2.0,
    min_gap_s=6.0,
    wait_after_s=10.0,
    excerpt_words=6,
    max_asides=3,
    excerpt_chars=2500,
    min_words=2,
    carry_verbatim=128000,
    handover_at=500000,
    force_at=800000,
    context_window=1000000,
    summary_budget_usd=2.0,
)
HANDOVER_CONFIG = VoiceConfig(
    effort="low",
    thinking="disabled",
    max_turns=1,
    max_budget_usd=2.0,
    style_items=2,
    retries=2,
    retry_backoff_s=0.0,
    connection_line=["The connection dropped, Denis."],
    spoken_record_enabled=True,
    enabled=True,
    aside_gap_s=2.0,
    min_gap_s=6.0,
    wait_after_s=10.0,
    excerpt_words=6,
    max_asides=3,
    excerpt_chars=2500,
    min_words=2,
    carry_verbatim=10,
    handover_at=20,
    force_at=30,
    context_window=40,
    summary_budget_usd=2.0,
)
RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)


def result(context_tokens: int | None = None) -> RunResult:
    return RESULT.model_copy(update={"context_tokens": context_tokens})


class Summarizer:
    """Stand-in for `ConversationSummarizer` that records its calls and returns one summary.

    `release` holds every call until it is set, `fail` raises while `fail_times` allows it, and
    `fail_times` of None fails every call.
    """

    def __init__(self):
        self.calls: list[tuple[str | None, list[str], str]] = []
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False
        self.fail_times: int | None = None

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Records the call and returns one summary once released."""
        self.calls.append((summary, lines, job_id))
        await self.release.wait()
        failed = self.fail_times is None or len(self.calls) <= self.fail_times
        if self.fail and failed:
            raise RuntimeError("summary pass failed")
        return "A summary."


async def style() -> str:
    return STYLE


async def until(condition):
    async with asyncio.timeout(2.0):
        while not condition():
            await asyncio.sleep(0.01)


def make_session(
    gateway: FakeClaudeGateway,
    tmp_path: Path,
    config: VoiceConfig = CONFIG,
    summarizer: Summarizer | None = None,
) -> VoiceSession:
    prompt = tmp_path / "voice.md"
    prompt.write_text(BASE_PROMPT)
    session = VoiceSession(
        gateway,
        config,
        prompt,
        tmp_path / "voice",
        style,
        summarizer or Summarizer(),
    )
    return session


HEARD = "[Person: Denis]: What did Ellsberg show?"
SAID = "[Said aloud]: Right, the urns."
ASK = f"[Style]: {STYLE}\n{HEARD}\n[Intent]: Word this sentence: The urn carries more."


async def test_the_session_runs_as_the_voice_role_with_thinking_off(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="Worded."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word("a segment") == "Worded."
    await session.close()
    [options] = gateway.opens
    assert (options["role"], options["effort"]) == ("voice", "low")
    assert options["job_id"].startswith("voice-")
    assert Path(options["system_prompt"]).parent == tmp_path / "voice"
    assert f"## How I talk now\n{STYLE}" in Path(options["system_prompt"]).read_text()
    assert options["cwd"] == tmp_path / "voice"
    assert options["max_turns"] == 1
    assert options["thinking"] == "disabled"
    assert options["partial"] is True
    assert options["auto_compact"] is False
    assert options["max_budget_usd"] == 2.0
    assert options.get("tools", ()) == ()
    assert gateway.sessions[0].prompts == ["a segment"]
    assert gateway.sessions[0].closed


async def test_one_session_serves_every_turn(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), RESULT], [TextDelta(text="Two."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word("first") == "One."
    assert await session.word("second") == "Two."
    await session.close()
    assert len(gateway.opens) == 1
    assert gateway.sessions[0].prompts == ["first", "second"]


async def test_a_handover_at_the_threshold_summarises_the_older_lines(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), result(20)])
    gateway.script("voice", [TextDelta(text="Two."), result(0)])
    summarizer = Summarizer()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    session.said("Right, the urns.")
    await session.word(ASK)
    await session._handover.wait()
    await session.word("second")
    await session.close()
    source = gateway.opens[0]["job_id"]
    assert summarizer.calls == [(None, [SAID, HEARD], source)]
    assert len(gateway.opens) == 2
    assert gateway.opens[1]["job_id"] != source
    assert gateway.sessions[1].prompts == ["second"]
    assert gateway.sessions[0].closed
    prompt = Path(gateway.opens[1]["system_prompt"]).read_text()
    assert "Earlier, in summary:\nA summary." in prompt
    assert "Most recently, word for word:\n[Said aloud]: One." in prompt


async def test_the_handover_thresholds_follow_the_configuration(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="One."), result(19)],
        [TextDelta(text="Two."), result(29)],
    )
    gateway.script("voice", [TextDelta(text="Three."), result(0)])
    summarizer = Summarizer()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    session.said("A line long enough to leave the carry window.")
    await session.word("[Intent]: first")
    assert len(gateway.opens) == 1
    await session.word("[Intent]: second")
    await session._handover.wait()
    await session.close()
    source = gateway.opens[0]["job_id"]
    assert len(gateway.opens) == 2
    assert summarizer.calls == [
        (None, ["[Said aloud]: A line long enough to leave the carry window."], source)
    ]


async def test_the_history_keeps_speech_thinking_and_said_lines_once(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="One."), RESULT],
        [TextDelta(text="Two."), RESULT],
        [TextDelta(text="<|nothing|>"), RESULT],
    )
    session = make_session(gateway, tmp_path)
    await session.start()
    await session.word(f"{ASK}\n[Thinking]: Hm, whether the kink carries it.")
    await session.word(ASK)
    await session.word(f"[Style]: {STYLE}\n[Guest 1]: And the second urn?\n[Intent]: Answer.")
    await session.close()
    assert session._handover.lines == [
        HEARD,
        "[Thinking]: Hm, whether the kink carries it.",
        "[Said aloud]: One.",
        "[Said aloud]: Two.",
        "[Guest 1]: And the second urn?",
    ]


async def test_a_handover_summarises_the_heard_and_said_lines_only(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), result(20)])
    gateway.script("voice", [TextDelta(text="Two."), result(0)])
    summarizer = Summarizer()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    session.said("Right, the urns.")
    await session.word(f"{ASK}\n[Thinking]: Hm, whether the kink carries it.")
    await session._handover.wait()
    await session.close()
    source = gateway.opens[0]["job_id"]
    assert summarizer.calls == [(None, [SAID, HEARD], source)]


async def test_a_handover_without_conversation_lines_keeps_the_summary(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="<|nothing|>"), result(20)])
    gateway.script("voice", [TextDelta(text="Two."), result(0)])
    summarizer = Summarizer()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    await session.word("[Thinking]: Hm, whether the kink carries it.\n[Intent]: An aside.")
    await session._handover.wait()
    await session.close()
    assert summarizer.calls == []
    assert "Earlier, in summary" not in Path(gateway.opens[1]["system_prompt"]).read_text()


async def test_a_forced_handover_carries_the_lines_without_a_summary_call(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), result(30)])
    gateway.script("voice", [TextDelta(text="Two."), result(0)])
    summarizer = Summarizer()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    session.said("Right, the urns.")
    await session.word(ASK)
    await session._handover.wait()
    await session.close()
    assert summarizer.calls == []
    assert len(gateway.opens) == 2
    prompt = Path(gateway.opens[1]["system_prompt"]).read_text()
    assert "Earlier, in summary" not in prompt
    assert "Most recently, word for word:\n[Said aloud]: One." in prompt


async def test_a_usage_pause_drops_the_session_and_the_next_clause_reopens(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), RESULT])
    gateway.script("voice", [TextDelta(text="Two."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word("first") == "One."
    paused = gateway.sessions[0]

    async def limit(prompt: str):
        raise UsagePausedError("Claude usage is spent.")
        yield

    paused.ask = limit
    with pytest.raises(UsagePausedError):
        await session.word("second")
    assert paused.closed
    assert session._handover.session is None
    assert await session.word("third") == "Two."
    await session.close()
    assert len(gateway.opens) == 2
    prompt = Path(gateway.opens[1]["system_prompt"]).read_text()
    assert "Most recently, word for word:\n[Said aloud]: One." in prompt


async def test_a_stream_that_ends_after_a_sentence_answers_once(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One.")])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word("[Intent]: first") == "One."
    assert len(gateway.opens) == 1
    await session.close()


async def test_a_connection_failure_at_startup_leaves_the_session_ready(tmp_path: Path):
    gateway = FakeClaudeGateway()
    original = gateway.open

    async def unreachable(*args, **kwargs):
        raise ConnectionTroubleError("connection dropped")

    gateway.open = unreachable
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    session = make_session(gateway, tmp_path)
    assert await session.start() == "failed"
    logger.remove(sink)
    assert session._handover.session is None
    assert any("Voice session stays closed" in warning for warning in warnings)
    gateway.open = original
    gateway.script("voice", [TextDelta(text="Worded."), RESULT])
    assert await session.word("first") == "Worded."
    await session.close()


async def test_a_connection_failure_drops_the_session_and_the_next_clause_reopens(
    tmp_path: Path,
):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("voice", [TextDelta(text="Two."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    with pytest.raises(ConnectionTroubleError):
        await session.word("first")
    assert gateway.sessions[0].closed
    assert session._handover.session is None
    assert await session.word("second") == "Two."
    await session.close()
    assert len(gateway.opens) == 2


async def test_a_session_lost_mid_reply_is_dropped_and_the_next_clause_reopens(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="Half"), Fail(ConnectionTroubleError("stream ended"))])
    gateway.script("voice", [TextDelta(text="Whole."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    with pytest.raises(ConnectionTroubleError):
        await session.word("first")
    assert gateway.sessions[0].closed
    assert session._handover.session is None
    assert await session.word("second") == "Whole."
    await session.close()


async def test_the_nothing_sentinel_is_not_stored_as_said(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="<|nothing|>"), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word(ASK) == "<|nothing|>"
    await session.close()
    assert session._handover.lines == [HEARD]


async def test_a_start_while_usage_is_spent_reports_the_usage_pause(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.available = False
    session = make_session(gateway, tmp_path)
    assert await session.start() == "usage_paused"
    assert gateway.opens == []
    await session.close()


async def test_word_answers_the_refusal_line_without_a_query_while_usage_is_spent(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), RESULT])
    session = make_session(gateway, tmp_path)
    assert await session.start() == "ready"
    line = "You've hit the Claude usage limit, Denis. I'll start again after 3:15am."
    gateway.available = False
    gateway.refusal = line
    assert await session.word(ASK) == line
    assert gateway.sessions[0].prompts == []
    await session.close()


async def test_interrupt_reaches_the_running_query(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    await session.interrupt()
    await session.close()
    assert gateway.sessions[0].interrupts == 1


async def test_a_handover_summary_fails_twice_then_the_third_attempt_swaps(
    tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(rolling_handover, "BACKOFF_S", 0.0)
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), result(20)])
    gateway.script("voice", [TextDelta(text="Two."), result(0)])
    summarizer = Summarizer()
    summarizer.fail = True
    summarizer.fail_times = 2
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    session.said("Right, the urns.")
    await session.word(ASK)
    await session._handover.wait()
    await session.close()
    assert len(summarizer.calls) == 3
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed
    prompt = Path(gateway.opens[1]["system_prompt"]).read_text()
    assert "Earlier, in summary:\nA summary." in prompt


async def test_a_turn_arriving_during_a_handover_runs_on_the_live_session(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="One."), result(20)],
        [TextDelta(text="Two."), RESULT],
    )
    gateway.script("voice", [TextDelta(text="Three."), RESULT])
    summarizer = Summarizer()
    summarizer.release.clear()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    await session.word(ASK)
    await until(lambda: len(summarizer.calls) == 1)
    assert await session.word("[Intent]: during") == "Two."
    assert len(gateway.opens) == 1
    summarizer.release.set()
    await session._handover.wait()
    assert len(gateway.opens) == 2
    assert "[Said aloud]: Two." in session._handover.lines
    assert await session.word("[Intent]: next") == "Three."
    await session.close()


async def test_two_words_during_a_handover_run_on_the_live_session(tmp_path: Path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="One."), result(20)],
        [TextDelta(text="Two."), RESULT],
        [TextDelta(text="Three."), RESULT],
    )
    gateway.script("voice", [TextDelta(text="Four."), RESULT])
    summarizer = Summarizer()
    summarizer.release.clear()
    session = make_session(gateway, tmp_path, HANDOVER_CONFIG, summarizer)
    await session.start()
    await session.word(ASK)
    await until(lambda: len(summarizer.calls) == 1)
    replies = await asyncio.gather(session.word("[Intent]: a"), session.word("[Intent]: b"))
    assert replies == ["Two.", "Three."]
    assert len(gateway.opens) == 1
    summarizer.release.set()
    await session._handover.wait()
    assert len(gateway.opens) == 2
    assert await session.word("[Intent]: next") == "Four."
    await session.close()


async def test_budget_detection_reads_the_subtype_not_the_prose(tmp_path: Path):
    gateway = FakeClaudeGateway()
    misleading = RESULT.model_copy(
        update={"is_error": True, "result": "Reached maximum budget ($2.00)"}
    )
    gateway.script("voice", [TextDelta(text="One."), misleading])
    session = make_session(gateway, tmp_path)
    await session.start()
    assert await session.word("[mind] first") == "One."
    assert len(gateway.opens) == 1
    await session.close()


async def test_a_budget_error_hands_over_and_raises_for_the_retry_path(tmp_path: Path):
    gateway = FakeClaudeGateway()
    budget = RESULT.model_copy(
        update={
            "subtype": "error_max_budget_usd",
            "is_error": True,
            "result": "The session stopped at its cap.",
        }
    )
    gateway.script("voice", [TextDelta(text="One."), budget])
    gateway.script("voice", [TextDelta(text="Two."), RESULT])
    session = make_session(gateway, tmp_path)
    await session.start()
    with pytest.raises(BudgetSpentError):
        await session.word("[mind] first")
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed
    assert await session.word("[mind] second") == "Two."
    await session.close()
