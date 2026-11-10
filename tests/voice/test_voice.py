import asyncio
import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from loguru import logger

from jarvis.config.voice_config import VoiceConfig
from jarvis.contracts import AnswerUnit, Heard, ThinkingParagraph, VoicePort
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.text_delta import TextDelta
from jarvis.voice import Voice
from jarvis.voice.voice import _missing
from tests.brain.fakes import same_shape
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_sdk_session import Fail, Hold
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
    aside_gap_s=0.05,
    min_gap_s=0.05,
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
TEXT = "What did Ellsberg show?"
HEARD = heard(TEXT)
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
        READER,
        style,
        lambda: False,
        prompt,
        tmp_path / "voice",
        owner(),
        Summarizer(),
        sleep=sleep,
    )


def test_voice_satisfies_voice_port():
    assert same_shape(Voice, VoicePort, ["opening", "draft", "discard_draft", "speak"])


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
    assert prompt.startswith(f"[Style]: {STYLE}\n")
    assert "[Person: Denis]: What did Ellsberg show?" in prompt
    assert "[Intent]: Word this complete sentence of the answer" in prompt
    assert "already said to Denis this turn" in prompt
    assert OPUS in prompt
    assert WORDED not in prompt


async def test_the_answer_prompt_has_one_line_per_speaker_and_addresses_the_last(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    two = Heard(runs=[*heard("Meet Angela.").runs, *heard(TEXT, "Angela", "PN-A").runs])
    [clause async for clause in voice.speak(None, two, events([AnswerUnit(text=OPUS)]))]
    await voice.close()
    prompt = gateway.sessions[0].prompts[0]
    assert f"[Person: Denis]: Meet Angela.\n[Person: Angela]: {TEXT}\n" in prompt
    assert "already said to Angela this turn" in prompt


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
    assert opening.startswith(f"[Style]: {STYLE}\n")
    assert f"[Person: Denis]: {TEXT}" in opening
    assert "[Intent]: Say the turn's first line" in opening
    assert "[Thinking]" not in opening and "[Said aloud]" not in opening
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
    assert all("[Thinking]" not in prompt for prompt in prompts)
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
    assert "[Thinking]" in aside_prompt and "kink at zero holding" in aside_prompt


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
    assert "The previous wording dropped or changed these" in retry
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
    assert "The previous wording dropped or changed these" in retry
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


def test_first_person_words_are_not_names():
    unit = "Sure, I'll stop listening."
    spoken = "Muted. Say my name when you need me, Denis."
    assert _missing(unit, spoken, frozenset({"Denis"})) == []
    assert _missing("Yes, I'm sure, and I've checked.", "Yes, I'd say so.") == []


async def test_an_empty_second_wording_speaks_the_first(tmp_path):
    unit = "The result does not explain the gap."
    first = "The result explains the gap."
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text=first), RESULT], [TextDelta(text="<|nothing|>"), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    clauses = [
        clause
        async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=unit)]))
    ]
    await voice.close()
    assert clauses[-1].text == first


async def test_a_nothing_answer_from_the_mind_stays_unsaid_without_a_query(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice")
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    mind = events([AnswerUnit(text="<|nothing|>")])
    clauses = [clause async for clause in voice.speak(None, HEARD, mind)]
    await voice.close()
    assert clauses == []
    assert gateway.sessions[0].prompts == []


DRAFT ="So, the urns against the lottery."


async def spin(condition, limit: int = 1000):
    """Yields to the loop until `condition` holds, within `limit` turns."""
    for _ in range(limit):
        if condition():
            return
        await asyncio.sleep(0)


def history(voice: Voice) -> list[str]:
    """Returns the lines of the voice session's history."""
    return list(voice._session._handover.lines)


async def test_a_covered_draft_plays_first_and_joins_the_history_once_taken(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=DRAFT), RESULT], [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(HEARD)
    line = await voice.opening(HEARD)
    stream = voice.speak(line, HEARD, events([AnswerUnit(text=OPUS)]))
    first = await anext(stream)
    before = history(voice)
    rest = [clause async for clause in stream]
    await voice.close()
    assert line == DRAFT
    assert (first.opener, first.lane, first.text) == (True, "bridge", DRAFT)
    assert [clause.text for clause in rest] == [WORDED]
    assert f"[Said aloud]: {DRAFT}" not in before
    assert f"[Said aloud]: {DRAFT}" in history(voice)
    draft_prompt, answer = gateway.sessions[0].prompts
    assert f"[Person: Denis]: {TEXT}" in draft_prompt
    assert "[Unspoken]" not in answer
    assert "[Intent]: Word this complete sentence" in answer
    assert len(gateway.opens) == 1


async def test_an_uncovered_draft_gives_way_to_a_fresh_opening(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=DRAFT), RESULT], [TextDelta(text=OPENING), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(heard("What did"))
    await spin(lambda: voice._drafter._draft.done())
    line = await voice.opening(HEARD)
    clauses = [clause async for clause in voice.speak(line, HEARD, events([]))]
    await voice.close()
    assert line == OPENING
    assert [clause.text for clause in clauses] == [OPENING]
    _, opening = gateway.sessions[0].prompts
    assert opening.startswith(f"[Unspoken]: {DRAFT}\n")
    assert f"[Person: Denis]: {TEXT}" in opening
    assert f"[Said aloud]: {DRAFT}" not in history(voice)


async def test_a_discarded_draft_reaches_the_next_query_once_as_an_unspoken_line(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text=DRAFT), RESULT],
        [TextDelta(text=OPENING), RESULT],
        [TextDelta(text=WORDED), RESULT],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(HEARD)
    await spin(lambda: voice._drafter._draft.done())
    voice.discard_draft()
    line = await voice.opening(HEARD)
    clauses = [
        clause async for clause in voice.speak(line, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    _, opening, answer = gateway.sessions[0].prompts
    assert [clause.text for clause in clauses] == [OPENING, WORDED]
    assert opening.startswith(f"[Unspoken]: {DRAFT}\n")
    assert "[Unspoken]" not in answer
    assert f"[Said aloud]: {DRAFT}" not in history(voice)
    assert f"[Unspoken]: {DRAFT}" in history(voice)


async def test_a_draft_holding_the_nothing_token_among_reasoning_leaves_the_opening_unsaid(
    tmp_path,
):
    reasoning = (
        'Denis is saying "Jeremy? You there?" He\'s addressing someone named Jeremy, not me, '
        "so this isn't meant for Jarvis. <|nothing|>."
    )
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=reasoning), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(heard("Jeremy? You there?"))
    line = await voice.opening(heard("Jeremy? You there?"))
    await voice.close()
    assert line == ""


async def test_a_good_draft_falling_short_of_the_committed_words_gives_a_fresh_opening(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice",
        [TextDelta(text="Yes, I'm here, Denis."), RESULT],
        [TextDelta(text=OPENING), RESULT],
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(heard("German, you there?"))
    await spin(lambda: voice._drafter._draft.done())
    line = await voice.opening(heard("Jarvis, you there?"))
    await voice.close()
    assert line == OPENING
    assert "[Person: Denis]: Jarvis, you there?" in gateway.sessions[0].prompts[1]
    assert gateway.sessions[0].prompts[1].startswith("[Unspoken]: Yes, I'm here, Denis.\n")


async def test_a_nothing_draft_leaves_the_opening_unsaid_and_the_answer_runs(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script(
        "voice", [TextDelta(text="<|nothing|>"), RESULT], [TextDelta(text=WORDED), RESULT]
    )
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    voice.draft(HEARD)
    line = await voice.opening(HEARD)
    clauses = [
        clause
        async for clause in voice.speak(line or None, HEARD, events([AnswerUnit(text=OPUS)]))
    ]
    await voice.close()
    assert line == ""
    assert [(clause.opener, clause.text) for clause in clauses] == [(False, WORDED)]
    assert len(gateway.sessions[0].prompts) == 2


async def test_a_draft_carries_the_lines_of_the_latest_turn(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT], [Hold(interval_s=0)])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    [clause async for clause in voice.speak(OPENER, HEARD, events([AnswerUnit(text=OPUS)]))]
    voice.draft(heard("And the second urn?"))
    await spin(lambda: len(gateway.sessions[0].prompts) == 2)
    await voice.close()
    prompt = gateway.sessions[0].prompts[1]
    assert f"[Said aloud]: {OPENER}\n[Said aloud]: {WORDED}\n" in prompt
    assert prompt.endswith(
        "[Intent]: Say the turn's first line: a short line that takes up what you just heard."
    )


async def test_the_name_of_the_person_answered_is_added_without_a_second_wording(tmp_path):
    unit = "Two that I've actually met: you, and Maya, your sister."
    worded = "Two that I've actually met, Denis: you, and Maya, your sister."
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


def test_an_added_name_outside_the_speech_lines_is_a_mismatch():
    assert _missing("It holds.", "It holds, Marcus.") == ["Marcus (added name)"]
    assert _missing("It holds.", "It holds, Marcus.", frozenset({"Marcus"})) == []
    assert _missing("It holds Maya.", "It holds.", frozenset({"Maya"})) == ["Maya (name)"]


async def test_one_summary_line_closes_each_voice_turn(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("voice", [TextDelta(text=WORDED), RESULT])
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    lines = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="INFO")
    async for _ in voice.speak(
        OPENER, HEARD, events([AnswerUnit(text=OPUS), AnswerUnit(text="<|nothing|>")])
    ):
        pass
    logger.remove(sink)
    await voice.close()
    summary = [line for line in lines if line.startswith("Voice turn:")]
    assert len(summary) == 1
    assert re.fullmatch(
        r"Voice turn: commit \S* first_sound \d+\.\d\ds first_answer \d+\.\d\ds "
        r"asides 0 unsaid 1",
        summary[0],
    )
    assert f"Mind sentence: {OPUS!r}" in lines
    assert f"Voice reply: {WORDED!r}" in lines
    assert "Voice reply: <|nothing|>" in lines


async def test_each_mind_sentence_is_worded_while_the_earlier_clause_plays(tmp_path):
    query_s, play_s = 0.2, 0.5
    gateway = FakeClaudeGateway()
    gateway.script("voice")
    voice = make_voice(gateway, tmp_path)
    await voice.start()
    started: list[float] = []
    running = 0
    overlap = 0

    async def word(prompt: str, draft: bool = False) -> str:
        nonlocal running, overlap
        running += 1
        overlap = max(overlap, running)
        started.append(asyncio.get_running_loop().time())
        await asyncio.sleep(query_s)
        running -= 1
        return "First clause." if "First unit." in prompt else "Second clause."

    voice._session.word = word
    loop = asyncio.get_running_loop()
    begin = loop.time()
    mind = delayed([AnswerUnit(text="First unit."), 0.05, AnswerUnit(text="Second unit.")])
    ready: list[tuple[str, float]] = []
    play_end = 0.0
    async for clause in voice.speak(None, HEARD, mind):
        ready.append((clause.text, loop.time() - begin))
        await asyncio.sleep(play_s)
        play_end = loop.time() - begin
    await voice.close()
    assert [text for text, _ in ready] == ["First clause.", "Second clause."]
    assert overlap == 1
    assert started[1] - begin < query_s + 0.1
    gap = ready[1][1] - play_end
    assert gap < 0.1
