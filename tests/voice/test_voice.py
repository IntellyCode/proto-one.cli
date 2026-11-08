import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import AnswerUnit, ThinkingParagraph, VoicePort
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.voice import Voice
from jarvis.voice.aside_validator import AsideValidator
from jarvis.voice.voice import _missing
from tests.brain.fakes import same_shape
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail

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
    aside_gap_s=0.05,
    min_gap_s=0.05,
    wait_after_s=60.0,
    excerpt_words=12,
    max_asides=3,
    excerpt_chars=2500,
    min_words=2,
    max_words=12,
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
HEARD = "What did Ellsberg show?"
OPENING = "Right, the two urns."
OPENER = "Right, the urns."
OPUS = "The urn holds more than the lottery, by a wide margin."
WORDED = "The urn carries more than the lottery."
ASIDE = "Hm, whether the kink at the origin carries it"
THOUGHT = "I am recalling how maxmin preferences create a kink at zero holding of an asset.\n\n"


class Summarizer:
    """Stand-in for `ConversationSummarizer` that records its calls and returns one summary."""

    def __init__(self):
        self.calls: list[tuple[str | None, list[str], str]] = []

    async def summarize(self, summary: str | None, lines: list[str], job_id: str) -> str:
        """Records the call and returns one summary."""
        self.calls.append((summary, lines, job_id))
        return "A summary."


async def style() -> str:
    return STYLE


async def events(items) -> AsyncIterator:
    for item in items:
        yield item


async def delayed(items) -> AsyncIterator:
    for item in items:
        if isinstance(item, float):
            await asyncio.sleep(item)
        else:
            yield item


def make_voice(
    gateway: FakeClaudeGateway,
    tmp_path: Path,
    config: VoiceConfig = CONFIG,
    sleep=asyncio.sleep,
) -> Voice:
    prompt = tmp_path / "voice.md"
    prompt.write_text(BASE_PROMPT)
    return Voice(
        gateway,
        config,
        AsideValidator(config.min_words, config.max_words, "Denis"),
        style,
        lambda: False,
        prompt,
        tmp_path / "voice",
        "Denis",
        Summarizer(),
        sleep=sleep,
    )


def test_voice_satisfies_voice_port():
    assert same_shape(Voice, VoicePort, ["opening", "speak"])


async def test_the_opener_is_clause_zero_and_the_answer_is_the_voice_words(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [(clause.opener, clause.lane, clause.text) for clause in clauses] == [
        (True, "bridge", OPENER),
        (False, "answer", WORDED),
    ]
    prompt = gateway.sessions[0].prompts[0]
    assert prompt.startswith(f"[voice] {STYLE}\n")
    assert '[heard] Denis said: "What did Ellsberg show?"' in prompt
    assert "[mind] Word this complete sentence of the answer" in prompt
    assert OPUS in prompt
    assert WORDED not in prompt


async def test_the_session_prompt_carries_the_style(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    system_prompt = Path(gateway.opens[0]["system_prompt"])
    await voice.close()
    text = system_prompt.read_text()
    assert text.startswith(BASE_PROMPT)
    assert f"## How I talk now\n{STYLE}" in text


async def test_a_social_opener_is_the_whole_reply(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [clause async for clause in voice.speak(OPENER, HEARD, events([]))]
    await voice.close()
    assert [clause.opener for clause in clauses] == [True]
    assert gateway.sessions[0].prompts == []


async def test_the_opening_line_is_worded_from_the_heard_words_alone(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text=OPENING), RESULT],
        [TextDelta(text=WORDED), RESULT],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    line = await voice.opening(HEARD)
    clauses = [
        clause
        async for clause in voice.speak(line, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert line == OPENING
    assert [(clause.opener, clause.lane, clause.text) for clause in clauses] == [
        (True, "bridge", OPENING),
        (False, "answer", WORDED),
    ]
    opening = gateway.sessions[0].prompts[0]
    assert opening.startswith(f"[voice] {STYLE}\n")
    assert f'[heard] Denis said: "{HEARD}"' in opening
    assert "[opening]" in opening
    assert "[mind]" not in opening and "[thinking]" not in opening
    assert OPUS not in opening


async def test_an_answer_with_no_thinking_speaks_the_opening_then_the_answer(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text=OPENING), RESULT],
        [TextDelta(text=WORDED), RESULT],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    line = await voice.opening(HEARD)
    clauses = [
        clause
        async for clause in voice.speak(line, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [(clause.opener, clause.text) for clause in clauses] == [
        (True, OPENING),
        (False, WORDED),
    ]
    prompts = gateway.sessions[0].prompts
    assert len(prompts) == 2
    assert all("[thinking]" not in prompt for prompt in prompts)
    assert not voice.connection_trouble


async def test_an_empty_opening_reply_leaves_the_turn_to_the_thinking(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="<|nothing|>"), RESULT],
        [TextDelta(text=ASIDE), RESULT],
        [TextDelta(text=WORDED), RESULT],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    line = await voice.opening(HEARD)
    mind = delayed([ThinkingParagraph(text=THOUGHT), 0.3, AnswerUnit(text=OPUS)])
    clauses = [clause async for clause in voice.speak(line or None, HEARD, mind)]
    await voice.close()
    assert line == ""
    assert [clause.lane for clause in clauses] == ["answer", "answer"]
    assert clauses[0].text == f"{ASIDE}."


async def test_thinking_speaks_an_aside_before_the_answer(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    mind = delayed([ThinkingParagraph(text=THOUGHT), 0.3, AnswerUnit(text=OPUS)])
    clauses = [clause async for clause in voice.speak(OPENER, HEARD, mind)]
    await voice.close()
    assert [clause.opener for clause in clauses] == [True, False, False]
    assert clauses[1].text == f"{ASIDE}."
    assert clauses[1].lane == "answer"
    aside_prompt, answer_prompt = gateway.sessions[0].prompts
    assert "[thinking]" in aside_prompt and "kink at zero holding" in aside_prompt


async def test_without_an_opener_the_thinking_phrase_is_the_first_sound(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    mind = delayed([ThinkingParagraph(text=THOUGHT), 0.3, AnswerUnit(text=OPUS)])
    clauses = [clause async for clause in voice.speak(None, HEARD, mind)]
    await voice.close()
    assert [(clause.opener, clause.lane) for clause in clauses] == [
        (False, "answer"),
        (False, "answer"),
    ]
    assert clauses[0].text == f"{ASIDE}."
    aside_prompt, answer_prompt = gateway.sessions[0].prompts


async def test_the_first_phrase_ignores_the_aside_gap_and_the_word_minimum(tmp_path):
    config = CONFIG.model_copy(
        update={"aside_gap_s": 30.0, "min_gap_s": 30.0, "excerpt_words": 12}
    )
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=ASIDE), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path, config)
    await voice.start()
    mind = delayed([ThinkingParagraph(text="Two urns."), 0.3, AnswerUnit(text=OPUS)])
    clauses = [clause async for clause in voice.speak(None, HEARD, mind)]
    await voice.close()
    assert clauses[0].text == f"{ASIDE}."


async def test_without_an_opener_and_no_thinking_the_voice_is_silent(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice")
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [clause async for clause in voice.speak(None, HEARD, events([]))]
    await voice.close()
    assert clauses == []
    assert gateway.sessions[0].prompts == []


async def test_a_humour_tag_is_silent_and_kept_for_the_record(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="That's ⟨h:deadpan_number⟩ small."), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert clauses[-1].text == "That's small."
    assert voice.last_humour_types == ["deadpan_number"]


async def test_a_humour_tag_split_across_the_stream_is_silent(tmp_path):
    """Old `test_removes_humour_tags` removed a tag arriving in two pieces.

    This test asserts the same through the voice's reply cleaning.
    """
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [
            TextDelta(text="That costs ⟨h:deadpan_"),
            TextDelta(text="number⟩ exactly 4.2 billion."),
            RESULT,
        ],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    unit = "That costs exactly 4.2 billion."
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == unit


async def test_one_session_words_every_turn(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="One."), RESULT], [TextDelta(text="Two."), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    first = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text="One.")]))
    ]
    second = [
        clause
        async for clause in voice.speak(None, HEARD, events([AnswerUnit(text="Two.")]))
    ]
    await voice.close()
    assert [clause.text for clause in first] == [OPENER, "One."]
    assert [clause.text for clause in second] == ["Two."]
    assert len(gateway.opens) == 1
    assert gateway.sessions[0].prompts[0] != gateway.sessions[0].prompts[1]


def retrying(**updates) -> VoiceConfig:
    """Returns a voice config with a recorded retry policy."""
    return CONFIG.model_copy(update={"retry_backoff_s": 0.5, **updates})


def sleeping(calls: list[float]):
    """Returns a sleep that records its delays."""

    async def sleep(delay: float):
        calls.append(delay)

    return sleep


async def test_a_transient_connection_failure_is_retried_before_the_sentence(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    calls: list[float] = []
    voice = make_voice(gateway, tmp_path, retrying(), sleeping(calls))
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, WORDED]
    assert calls == [0.5]
    assert len(gateway.opens) == 2
    assert not voice.connection_trouble


async def test_a_budget_error_hands_over_and_the_sentence_is_worded_again(tmp_path):
    gateway = FakeClaudeGateway()
    budget = RESULT.model_copy(
        update={
            "subtype": "error_max_budget_usd",
            "is_error": True,
            "result": "The session stopped at its cap.",
        }
    )
    gateway.script("voice", [TextDelta(text="Partial."), budget])
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, WORDED]
    assert not voice.connection_trouble
    assert len(gateway.opens) == 2
    assert gateway.sessions[0].closed


async def test_every_connection_failure_speaks_the_line_and_stops_the_answer(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("voice", [Fail(ConnectionTroubleError("connection dropped"))])
    gateway.script("voice", [Fail(ConnectionTroubleError("connection dropped"))])
    calls: list[float] = []
    voice = make_voice(gateway, tmp_path, retrying(), sleeping(calls))
    await voice.start()
    mind = events([AnswerUnit(text=OPUS), AnswerUnit(text="A second sentence.")])
    clauses = [clause async for clause in voice.speak(OPENER, HEARD, mind)]
    await voice.close()
    assert [clause.text for clause in clauses] == [
        OPENER,
        "The connection dropped, Denis.",
    ]
    assert calls == [0.5, 1.0]
    assert voice.connection_trouble
    assert voice.unspoken == [OPUS]


async def test_an_empty_reply_is_retried_before_the_sentence(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER, WORDED]
    assert len(gateway.sessions[0].prompts) == 2


NUMBER_FORMS = [
    ("There are 3 pages.", "There are three pages."),
    ("There are 60 pages.", "There are sixty pages."),
    ("There are 28 pages.", "There are twenty-eight pages."),
    ("There are 100 pages.", "There are one hundred pages."),
    ("There are 2000 pages.", "There are two thousand pages."),
    ("It began in 1921.", "It began in nineteen twenty-one."),
    ("About 12% changed.", "About twelve percent changed."),
    ("The range is 10 to 20 percent.", "The range is ten to twenty percent."),
]


@pytest.mark.parametrize(("unit", "spoken"), NUMBER_FORMS)
def test_a_number_in_digits_and_in_words_reads_as_one_value(unit, spoken):
    assert _missing(unit, spoken) == []
    assert _missing(spoken, unit) == []


def test_a_changed_number_is_reported():
    assert _missing("It costs 60 dollars.", "It costs fifty dollars.") == [
        "60 (number)",
        "50 (added number)",
    ]


async def test_the_logged_percentage_wording_is_not_a_change(tmp_path):
    unit = (
        "On the numbers, it says about 60 percent of people dislike ambiguity, "
        "12 percent don't mind it, and 28 percent prefer it."
    )
    worded = (
        "On the numbers, it says about sixty percent of people dislike ambiguity, "
        "twelve percent don't mind it, and twenty-eight percent prefer it."
    )
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=worded), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == worded
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_year_and_a_percentage_survive_the_wording(tmp_path):
    unit = "In 1921, 50% of the firms failed."
    worded = "In nineteen twenty-one, fifty percent of the firms failed."
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=worded), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == worded
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_citation_survives_the_wording(tmp_path):
    unit = "Klibanoff, Marinacci and Mukerji (2005) show the effect."
    worded = "Klibanoff, Marinacci and Mukerji (2005) show the effect clearly."
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=worded), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == worded
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_sentence_opener_is_not_a_name(tmp_path):
    unit = "However, the urns carry more."
    worded = "The urns carry more than before."
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=worded), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == worded
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_mid_sentence_name_is_kept_and_a_dropped_one_is_asked_again(tmp_path):
    unit = "The Ellsberg paper shows the effect."
    changed = "The paper shows the effect."
    kept = "The Ellsberg paper shows the effect."
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text=changed), RESULT], [TextDelta(text=kept), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == kept
    retry = gateway.sessions[0].prompts[1]
    assert "[missing]" in retry
    assert "Ellsberg (name)" in retry


async def test_a_dropped_negation_is_asked_again_with_the_missing_word(tmp_path):
    unit = "The result does not explain the gap."
    changed = "The result explains the gap."
    kept = "The result does not explain the gap."
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text=changed), RESULT], [TextDelta(text=kept), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == kept
    retry = gateway.sessions[0].prompts[1]
    assert "[missing]" in retry
    assert "not (negation)" in retry


async def test_a_second_mismatch_is_spoken_anyway_and_both_texts_logged(tmp_path):
    unit = "The result does not explain the gap."
    first = "The result explains the gap."
    second = "The result clarifies the gap."
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text=first), RESULT], [TextDelta(text=second), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    logger.remove(sink)
    await voice.close()
    assert clauses[-1].text == second
    assert any(first.rstrip(".") in warning for warning in warnings)
    assert any(second.rstrip(".") in warning for warning in warnings)


async def test_a_legitimate_shortening_keeps_every_fact_and_is_spoken_once(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert clauses[-1].text == WORDED
    assert len(gateway.sessions[0].prompts) == 1


async def test_a_failure_mid_answer_speaks_the_line_after_two_sentences(tmp_path):
    connection = ConnectionTroubleError("connection dropped")
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="One sentence."), RESULT],
        [TextDelta(text="Two sentence."), RESULT],
        [Fail(connection)],
    )
    gateway.script("voice", [Fail(connection)])
    gateway.script("voice", [Fail(connection)])
    voice = make_voice(gateway, tmp_path, retrying(), sleeping([]))
    await voice.start()
    mind = events(
        [
            AnswerUnit(text="One sentence."),
            AnswerUnit(text="Two sentence."),
            AnswerUnit(text="Three sentence."),
        ]
    )
    clauses = [clause async for clause in voice.speak(OPENER, HEARD, mind)]
    await voice.close()
    assert [clause.text for clause in clauses] == [
        OPENER,
        "One sentence.",
        "Two sentence.",
        "The connection dropped, Denis.",
    ]
    assert voice.unspoken == ["Three sentence."]


async def test_the_network_returning_on_the_next_turn_words_the_sentence(tmp_path):
    connection = ConnectionTroubleError("connection dropped")
    gateway = FakeClaudeGateway()
    gateway.script("voice", [Fail(connection)])
    gateway.script("voice", [Fail(connection)])
    gateway.script("voice", [Fail(connection)])
    voice = make_voice(gateway, tmp_path, retrying(), sleeping([]))
    await voice.start()
    first = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    assert [clause.text for clause in first] == [OPENER, "The connection dropped, Denis."]
    assert voice.connection_trouble
    gateway.script("voice", [TextDelta(text="Fourth sentence."), RESULT])
    second = [
        clause
        async for clause in voice.speak(
            None, HEARD, events([AnswerUnit(text="Fourth sentence.")])
        )
    ]
    await voice.close()
    assert [clause.text for clause in second] == ["Fourth sentence."]
    assert not voice.connection_trouble


async def test_a_nothing_reply_leaves_the_sentence_unsaid_without_a_retry(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text="<|nothing|>"), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert [clause.text for clause in clauses] == [OPENER]
    assert len(gateway.sessions[0].prompts) == 1
