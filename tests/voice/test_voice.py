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


async def test_a_clause_carries_the_unit_as_written_without_tags_and_markup():
    clauses = await spoken(Voice(READER), "Hi **Morgan**,\n", "Dry as toast. ⟨h: understatement⟩")
    assert [clause.written for clause in clauses] == ["Hi Morgan,\n", "Dry as toast. "]
    assert [clause.text for clause in clauses] == ["Hi Morgan,.", "Dry as toast."]


async def test_a_clause_carries_the_speech_id_of_its_unit():
    async def tagged() -> AsyncIterator[AnswerUnit]:
        yield AnswerUnit(text="One. ", speech_id="S1")
        yield AnswerUnit(text="Two.\n\n", speech_id="S1")
        yield AnswerUnit(text="Three.")

    clauses = [clause async for clause in Voice(READER).speak(tagged())]
    assert [clause.speech_id for clause in clauses] == ["S1", "S1", None]
    assert clauses[1].written == "Two.\n\n"


async def test_an_opener_unit_is_an_opener_clause():
    async def opened() -> AsyncIterator[AnswerUnit]:
        yield AnswerUnit(text="Right then. ", opener=True)
        yield AnswerUnit(text="The urn wins. ")

    clauses = [clause async for clause in Voice(READER).speak(opened())]
    assert [(clause.written, clause.opener) for clause in clauses] == [
        ("Right then. ", True),
        ("The urn wins. ", False),
    ]
