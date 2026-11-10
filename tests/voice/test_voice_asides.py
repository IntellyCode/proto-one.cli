import asyncio
from pathlib import Path

import pytest

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import AnswerUnit, ThinkingParagraph
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.voice import Voice
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Hold
from tests.fakes.owner import owner
from tests.turns.fakes import heard
from tests.voice.fakes import READER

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
    aside_gap_s=0.5,
    min_gap_s=0.5,
    wait_after_s=60.0,
    excerpt_words=12,
    max_asides=3,
    excerpt_chars=2500,
    min_words=2,
    carry_verbatim=128000,
    handover_at=500000,
    force_at=800000,
    context_window=1000000,
    summary_budget_usd=2.0,
)
RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.001, stop_reason="end_turn", is_error=False, result=""
)
STYLE = "- I say actually when I change course."
BASE_PROMPT = "You are Jarvis's voice.\n"
HEARD = heard("What did Ellsberg show?")
OPENER = "Right, the urns."
OPUS = "The urn holds more than the lottery, by a wide margin."
WORDED = "The urn carries more than the lottery."
ASIDE = "Hm, whether the kink at the origin carries it"
ASIDE_TWO = "Well, the learning side matters more"
WAIT = "Give me a few more seconds on this"
LONG = "Kinks in the utility are where the band comes from, and that carries all of it here"
THOUGHT = "I am recalling how maxmin preferences create a kink at zero holding of an asset. "
SECOND_THOUGHT = "Now the learning case, and whether the effect fades as data comes in. "
NO_EXCERPT = "I'm still turning the kink over"


class Summarizer:
    """Stand-in for `ConversationSummarizer` that returns one summary."""

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Returns one summary."""
        return "A summary."


class SteppingClock:
    """Monotonic time that moves one fixed step on every reading."""

    def __init__(self, step: float = 1.0, start: float = 1_000_000.0):
        self._time = start
        self._step = step

    def now(self) -> float:
        """Returns the current time and advances the clock."""
        value = self._time
        self._time += self._step
        return value


async def style() -> str:
    return STYLE


async def spin(condition, limit: int = 1000) -> bool:
    """Yields to the loop until `condition` holds, within `limit` turns."""
    for _ in range(limit):
        if condition():
            return True
        await asyncio.sleep(0)
    return False


async def phrased(session, count: int = 1):
    """Waits until `count` prompts have been sent, then lets the replies stream."""
    await spin(lambda: len(session.prompts) >= count)
    for _ in range(20):
        await asyncio.sleep(0)


def make_voice(
    gateway: FakeClaudeGateway,
    tmp_path: Path,
    config: VoiceConfig = CONFIG,
    playing=lambda: False,
    now=None,
) -> Voice:
    prompt = tmp_path / "voice.md"
    prompt.write_text(BASE_PROMPT)
    return Voice(
        gateway,
        config,
        READER,
        style,
        playing,
        prompt,
        tmp_path / "voice",
        owner(),
        Summarizer(),
        now=now or SteppingClock().now,
    )


async def collect(voice: Voice, mind) -> list:
    return [clause async for clause in voice.speak(OPENER, HEARD, mind())]


async def test_a_quick_answer_after_thinking_speaks_no_aside(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path, CONFIG.model_copy(update={"min_gap_s": 1000.0}))
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [(clause.opener, clause.text) for clause in clauses] == [
        (True, OPENER),
        (False, WORDED),
    ]


async def test_a_thought_is_worded_as_an_aside_after_aside_gap_s(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [(clause.opener, clause.lane, clause.text) for clause in clauses] == [
        (True, "bridge", OPENER),
        (False, "answer", f"{ASIDE}."),
        (False, "answer", WORDED),
    ]
    aside_prompt, answer_prompt = session.prompts
    assert aside_prompt.startswith(f"[Style]: {STYLE}\n")
    assert "[Person: Denis]: What did Ellsberg show?" in aside_prompt
    assert "[Thinking]: I am recalling" in aside_prompt


async def test_a_held_aside_waits_while_jarvis_speaks_and_drops_at_the_answer(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path, playing=lambda: True)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False]


async def test_asides_keep_min_gap_s_start_to_start(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text=ASIDE), RESULT],
        [TextDelta(text=ASIDE_TWO), RESULT],
        [TextDelta(text=WORDED), RESULT],
    )
    time = {"now": 0.0}
    voice = make_voice(
        gateway,
        tmp_path,
        CONFIG.model_copy(update={"min_gap_s": 5.0}),
        now=lambda: time["now"],
    )
    await voice.start()
    session = gateway.sessions[0]
    first_aside = asyncio.Event()

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        time["now"] = 5.0
        await spin(first_aside.is_set)
        time["now"] = 9.9
        yield ThinkingParagraph(text=SECOND_THOUGHT)
        await phrased(session, 2)
        yield AnswerUnit(text=OPUS)

    clauses = []
    async for clause in voice.speak(OPENER, HEARD, mind()):
        clauses.append(clause)
        if clause.text == f"{ASIDE}.":
            first_aside.set()
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, f"{ASIDE}.", WORDED]
    assert len(session.prompts) == 3
    assert "[Thinking]" in session.prompts[0]
    assert "[Thinking]" in session.prompts[1]
    assert "[Intent]: Word this complete sentence" in session.prompts[2]


async def test_a_skipped_aside_stays_silent(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text="<|nothing|>"), RESULT], [TextDelta(text=WORDED), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False]


@pytest.mark.parametrize(
    "reply",
    [
        "Checking the 73 newton tension",
        "Taking a careful moment with this one",
        "Denis is reaching for a name here",
        "So the answer is the kink at zero",
    ],
)
async def test_every_worded_aside_is_spoken(tmp_path, reply):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=reply), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False, False]
    assert clauses[1].text.startswith(reply)


async def test_a_long_aside_plays_whole(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=LONG), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, f"{LONG}.", WORDED]


async def test_a_long_think_without_an_excerpt_asks_once_for_more_time(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WAIT), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path, CONFIG.model_copy(update={"wait_after_s": 0.5}))
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text="Hm")
        await phrased(session)
        yield ThinkingParagraph(text="Hm")
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, f"{WAIT}.", WORDED]
    assert "Ask Denis for a little more time" in session.prompts[0]
    assert len(session.prompts) == 2


async def test_the_first_answer_word_drops_the_aside_being_phrased(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [Hold(interval_s=0)], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        await phrased(session)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False]
    assert session.interrupts == 1


async def test_thinking_after_the_answer_starts_is_left_unnarrated(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield AnswerUnit(text=OPUS)
        yield ThinkingParagraph(text=THOUGHT)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False]
    assert len(session.prompts) == 1
    assert "[Intent]: Word this complete sentence" in session.prompts[0]


async def test_a_disabled_narrator_words_the_answer_without_asides(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path, CONFIG.model_copy(update={"enabled": False}))
    await voice.start()
    session = gateway.sessions[0]

    async def mind():
        yield ThinkingParagraph(text=THOUGHT)
        yield AnswerUnit(text=OPUS)

    clauses = await collect(voice, mind)
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False]
    assert len(session.prompts) == 1


async def test_an_error_in_the_mind_stream_reaches_the_caller(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice")
    voice = make_voice(gateway, tmp_path, CONFIG.model_copy(update={"enabled": False}))
    await voice.start()

    async def broken():
        yield ThinkingParagraph(text=THOUGHT)
        raise RuntimeError("mind failed")

    with pytest.raises(RuntimeError, match="mind failed"):
        async for _ in voice.speak(OPENER, HEARD, broken()):
            pass
    await voice.close()


async def test_closing_the_clause_stream_cancels_the_mind_and_waits_for_it(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    stopped = asyncio.Event()
    finished = []

    async def mind():
        try:
            yield AnswerUnit(text=OPUS)
            await stopped.wait()
        finally:
            finished.append(True)

    stream = voice.speak(None, HEARD, mind())
    assert (await anext(stream)).text == WORDED
    await stream.aclose()
    await voice.close()
    assert finished == [True]
