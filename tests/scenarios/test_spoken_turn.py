"""A spoken or typed line, its reply, and what lasts."""

import pytest

from tests.rig.steps import say


async def test_a_spoken_question_is_answered_aloud_and_recorded(rig):
    rig.claude.mind = lambda query: [say("It is ten past nine.")]
    async with rig.run() as j:
        j.say("what time is it?")
        await j.turns_reach(2)
        assert j.turns() == [("user", "what time is it?"), ("assistant", "It is ten past nine.")]
        assert j.heard == "It is ten past nine."
    assert j.code == 0


async def test_a_typed_line_is_answered_on_screen_and_recorded(rig):
    rig.claude.mind = lambda query: [say("Hello Alex.")]
    async with rig.run("text") as j:
        j.type("hello there")
        await j.turns_reach(2)
        await j.until(lambda: "Hello Alex." in j.screen)
        assert j.turns() == [("user", "hello there"), ("assistant", "Hello Alex.")]
        assert [record["channel"] for record in j.records()] == ["text", "text"]


async def test_a_reply_of_two_paragraphs_is_heard_whole_and_recorded_as_one_turn(rig):
    rig.claude.mind = lambda query: [say("The lab is free."), say("Your slot starts at noon.")]
    async with rig.run() as j:
        j.say("is the lab free?")
        await j.turns_reach(2)
        await j.quiet()
        assert j.heard == "The lab is free. Your slot starts at noon."
        reply = j.turns()[1][1]
        assert reply.split() == "The lab is free. Your slot starts at noon.".split()
        assert len(j.turns()) == 2


@pytest.mark.xfail(strict=True, reason="passes with step 5, one rewind path (R3, R4)")
async def test_a_pause_inside_a_sentence_sends_the_whole_utterance_as_one_message(rig):
    rig.claude.mind = lambda query: [say("Booked.")]
    async with rig.run() as j:
        j.say("Book the lab")
        j.say("for Thursday please.", after=0.3)
        await j.turns_reach(2)
        await j.quiet()
        answered = j.claude.asked("Thursday")[-1]
        assert len(answered.users()) == 1
        assert "[Listening]" not in answered.holds() + answered.text
