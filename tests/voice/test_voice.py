from collections.abc import AsyncIterator

from jarvis.contracts import AnswerUnit
from jarvis.voice import Voice
from tests.voice.fakes import READER


async def units(*texts: str) -> AsyncIterator[AnswerUnit]:
    for text in texts:
        yield AnswerUnit(text=text)


async def spoken(voice: Voice, *texts: str):
    return [clause async for clause in voice.speak(units(*texts))]


async def test_each_unit_is_one_answer_clause_in_order():
    clauses = await spoken(Voice(READER), "The urn wins. ", "Two to one ")
    assert [(clause.text, clause.lane, clause.opener) for clause in clauses] == [
        ("The urn wins.", "answer", False),
        ("Two to one.", "answer", False),
    ]


async def test_a_nothing_unit_stays_silent():
    clauses = await spoken(Voice(READER), "<|nothing|>", "Right. ", "   ")
    assert [clause.text for clause in clauses] == ["Right."]


async def test_humour_tags_leave_the_text_and_collect_in_clause_order():
    voice = Voice(READER)
    clauses = await spoken(
        voice, "Dry as toast. ⟨h: understatement⟩", "Plain. ", "Big one. ⟨h: absurd_juxtaposition⟩"
    )
    assert [clause.text for clause in clauses] == ["Dry as toast.", "Plain.", "Big one."]
    assert voice.last_humour_types == ["understatement", "absurd_juxtaposition"]
