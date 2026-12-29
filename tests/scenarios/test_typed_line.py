"""A typed line: it stops Jarvis, and waits for the sentence the owner is speaking."""

import asyncio

import pytest

from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import say, use, wait

STORY = "Once upon a time " + " ".join(f"step{i}" for i in range(60)) + "."


@pytest.fixture
def rig(rig):
    rig.set(
        audio={"echo_cancel": True}, automation={"terminal": True}, claude={"permissions": "auto"}
    )
    return rig


def newest(query) -> str:
    """The last line of a prompt: the words or the news the turn is about."""
    return query.prompt.rsplit("\n", 1)[-1]


async def test_a_typed_line_over_a_spoken_reply_stops_it_and_is_answered(rig):
    rig.claude.mind = lambda query: (
        [say("Friday it is.")] if "Friday" in newest(query) else [say(STORY)]
    )
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: len(j.room.heard) >= 4)
        j.type("make it Friday")
        await j.until(lambda: "Friday it is." in j.screen)
        assert len(j.room.heard) < len(STORY.split())
        await j.turns_reach(4)
        told, answered = [row for row in j.records() if row["speaker"] == "assistant"]
        assert told["was_interrupted"] and not answered["was_interrupted"]
        assert "step59" not in j.screen
        assert answered["text"] == "Friday it is."


async def test_a_typed_line_over_a_tool_keeps_its_result_and_is_answered(rig):
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    rig.claude.mind = lambda query: (
        [say("Yes.")]
        if "again" in newest(query)
        else [use("terminal_run", folder=str(rig.config.paths.wiki_dir)), say("It is open.")]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: rig.mac.ran("do script"))
        j.type("and again please")
        await j.silence(0.2)
        done.set()
        await j.until(lambda: "Yes." in j.screen)
        assert "open." not in j.heard + j.screen
        assert "window 7" in j.claude.asked("again")[-1].holds().lower()


async def test_a_typed_line_over_news_before_its_sound_is_answered_first(rig):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)
    gate = asyncio.Event()

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif "what day" in newest(query):
            yield say("Friday it is.")
        else:
            yield wait(gate)
            yield say("The parser is done.")

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        await j.quiet()
        builder.finish("All ninety tests of the parser pass.")
        await j.until(lambda: j.claude.asked("ninety tests"))
        j.type("what day is it")
        gate.set()
        await j.until(lambda: "Friday it is." in j.screen)
        assert "what day is it" in [text for _, text in j.turns()]


async def test_a_line_typed_while_he_speaks_is_answered_with_his_sentence(rig):
    rig.claude.mind = lambda query: [say("Noted.")]
    async with rig.run() as j:
        j.say("please remember the meeting with Alex is on Friday at noon.")
        await j.until(lambda: any(getattr(e, "new", None) == "user_speaking" for e in rig.events))
        j.type("room twelve")
        await j.until(lambda: "Noted." in j.heard)
        await j.turns_reach(3)
        await j.quiet()
        asked = j.claude.asked("room twelve")
        assert len(asked) == 1
        prompt = asked[0].prompt
        assert prompt.index("meeting with Alex") < prompt.index("room twelve")
        assert [speaker for speaker, _ in j.turns()] == ["user", "user", "assistant"]
        assert j.turns()[1][1] == "room twelve"
        assert j.heard == "Noted."


async def test_in_text_mode_a_typed_line_stops_the_reply_being_written(rig):
    gate = asyncio.Event()
    rig.claude.mind = lambda query: (
        [say("Friday it is.")]
        if "Friday" in newest(query)
        else [say("First part."), wait(gate), say("Second part.")]
    )
    async with rig.run("text") as j:
        j.type("tell me two things")
        await j.until(lambda: sum(r[1] == "speak" for r in j.claude.results) == 1)
        j.type("make it Friday")
        gate.set()
        await j.until(lambda: "Friday it is." in j.screen)
        assert "Second part." not in j.screen
        await j.turns_reach(4)
        told, answered = [row for row in j.records() if row["speaker"] == "assistant"]
        assert told["was_interrupted"] and answered["text"] == "Friday it is."
