"""What System 1 reads for his words: the whole utterance, once, as the recogniser last heard it."""

import asyncio

import pytest

from tests.rig.steps import say, use, wait, write

LONG = "the lab is free all of tomorrow morning and most of the afternoon as well"


@pytest.fixture
def rig(rig):
    rig.set(turns={"commit_silence_s": 1.2})
    return rig


def booking(gate: asyncio.Event):
    """Answers "please" at once and "hello" with a greeting; every other draft waits."""

    def answer(query):
        said = query.prompt.rsplit("]: ", 1)[-1]
        if "please" in said:
            yield say("Booked.")
        elif "hello" in said:
            yield say("Hi.")
        elif "lunch" in said:
            yield say("At noon.")
        elif "single word" in said:
            yield write("ready")
        else:
            yield wait(gate)

    return answer


async def test_a_word_the_recogniser_improves_is_read_once_in_its_better_form(rig):
    rig.voices.mishear("lab", as_="lamp")
    rig.claude.mind = booking(asyncio.Event())
    async with rig.run() as j:
        j.say("Book the lab")
        await j.until(lambda: j.claude.asked("lamp"))
        j.say("for Thursday please.")
        await j.until(lambda: "Booked." in j.heard)
        await j.quiet()
        query = j.claude.asked("Thursday")[-1]
        assert query.holds().count("Book the lab") == 1
        assert "lamp" not in query.holds() + query.text
        assert j.turns()[0] == ("user", "Book the lab for Thursday please.")


async def test_a_word_heard_poorly_in_a_spoken_turn_is_named_to_system_1(rig):
    rig.voices.unsure.add("Thursday")
    rig.claude.mind = booking(asyncio.Event())
    async with rig.run() as j:
        j.say("Thursday please.")
        await j.until(lambda: "Booked." in j.heard)
        assert '[Hearing]: heard poorly: "Thursday"' in j.claude.asked("please")[-1].text


async def coughed_over_a_question(rig) -> list:
    """Asks the day, coughs while the draft waits, and returns the queries System 1 received."""
    gate = asyncio.Event()

    def answer(query):
        yield wait(gate)
        yield say("Friday.")

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("what day is it?")
        await j.until(lambda: j.claude.asked("day"))
        await j.silence(0.2)
        j.room.cough()
        await j.silence(0.5)
        gate.set()
        await j.turns_reach(2)
        assert j.turns() == [("user", "what day is it?"), ("assistant", "Friday.")]
        return j.claude.asked()


async def test_a_cough_that_changes_no_word_keeps_the_draft(rig):
    assert len(await coughed_over_a_question(rig)) == 1


async def test_a_cough_that_changes_a_word_gives_system_1_the_better_word_once(rig):
    rig.voices.mishear("it?", as_="at?")
    asked = await coughed_over_a_question(rig)
    assert len(asked) == 2
    assert asked[-1].holds().count("what day is it?") == 1
    assert "at?" not in asked[-1].holds() + asked[-1].text


async def test_a_filler_the_recogniser_drops_leaves_the_word_after_it(rig):
    rig.voices.fillers.add("um")
    gate = asyncio.Event()
    rig.claude.mind = lambda query: [wait(gate), say("Sent.")]
    async with rig.run() as j:
        j.say("send it to um")
        await j.until(lambda: j.claude.asked("send it"))
        j.say("Martin.")
        await j.silence(0.6)
        gate.set()
        await j.turns_reach(2)
        assert j.turns()[0] == ("user", "send it to Martin.")
        assert "Martin" in j.claude.asked()[-1].prompt


async def test_lines_exchanged_during_a_handover_are_carried_once_over_replaced_drafts(rig):
    rig.set(responder={"handover_at": 100, "force_at": 1_000_000, "carry_verbatim": 1})
    summarised = asyncio.Event()

    def passes(query):
        if "Summary so far" in query.prompt:
            yield wait(summarised)
            yield write("They greeted.")
        else:
            yield write("NOTHING NEW")

    rig.claude.passes = passes
    rig.claude.mind = booking(asyncio.Event())
    async with rig.run() as j:
        rig.claude.context_tokens = 200
        j.say("hello there.")
        await j.until(lambda: "Hi." in j.heard)
        await j.quiet()
        rig.claude.context_tokens = None
        first = next(c for c in rig.claude.clients if c.kind == "system1")
        j.say("when is lunch?")
        await j.until(lambda: "At noon." in j.heard)
        await j.quiet()
        summarised.set()
        await j.until(lambda: not first.connected)
        for piece in ["Book the lab", "on the second floor"]:
            j.say(piece)
            await j.until(lambda piece=piece: len(j.claude.asked(piece)) == 1)
        j.say("for Thursday please.")
        await j.until(lambda: "Booked." in j.heard)
        query = j.claude.asked("please")[-1]
        assert query.holds().count("when is lunch?") == 1
        assert query.holds().count("Book the lab") == 1


async def test_two_lines_typed_while_he_speaks_arrive_as_two_lines(rig):
    rig.claude.mind = lambda query: [say("Noted.")]
    async with rig.run() as j:
        j.say("please remember that the lab is free on Friday at noon.")
        await j.until(lambda: any(getattr(e, "new", None) == "user_speaking" for e in rig.events))
        j.type("check the oven")
        j.type("and the lights")
        await j.until(lambda: "Noted." in j.heard)
        assert "\n[Typed]: check the oven\n[Typed]: and the lights" in j.claude.asked()[-1].prompt


async def test_a_reload_asked_for_by_voice_continues_the_conversation(rig):
    def answer(query):
        if "reload now" in query.prompt:
            yield use("reload")
            yield say("Reloading.")
        else:
            yield say("I am back.")

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("please reload now.")
        await j.until(j.app.done)
    assert j.code == 3
    async with rig.run() as j:
        await j.until(lambda: "I am back." in j.heard)
        assert "The reload succeeded." in rig.claude.asked()[-1].prompt
        assert len({record["conversation_id"] for record in j.records()}) == 1
        assert ("user", "please reload now.") in j.turns()
