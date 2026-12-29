"""Cutting Jarvis off: by voice, by the stop key, and what each leaves behind."""

import asyncio

import pytest

from jarvis.contracts import SpeechStarted
from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.mouth import Mouth
from tests.rig.steps import say, silent, use, wait

STORY = "Once upon a time " + " ".join(f"step{i}" for i in range(60)) + "."


@pytest.fixture
def rig(rig):
    rig.set(
        audio={"echo_cancel": True}, automation={"terminal": True}, claude={"permissions": "auto"}
    )
    return rig


def story_then(reply: str, word: str):
    """A long story, and `reply` once `word` was said."""
    return lambda query: [say(reply)] if word in query.prompt else [say(STORY)]


async def test_speech_over_a_reply_cuts_it_and_the_record_holds_what_was_heard(rig):
    rig.claude.mind = story_then("Friday it is.", "Friday")
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: len(j.room.heard) >= 4)
        j.say("no wait stop make it Friday please.")
        await j.turns_reach(4)
        told = j.records()[1]
        assert told["was_interrupted"]
        kept = told["text"].rstrip("…").split()
        assert 4 <= len(kept) < len(STORY.split())
        assert STORY.startswith(" ".join(kept))
        assert set(kept[:-1]) <= set(j.room.heard)
        assert j.turns()[3][1] == "Friday it is."


async def test_the_stop_key_ends_a_reply_that_plays(rig):
    rig.claude.mind = story_then("Friday it is.", "Friday")
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: len(j.room.heard) >= 4)
        j.stop()
        await j.turns_reach(2)
        await j.quiet()
        assert len(j.room.heard) < len(STORY.split())
        assert j.records()[1]["was_interrupted"]
        j.say("make it Friday please.")
        await j.until(lambda: j.heard.endswith("Friday it is."))


async def test_the_stop_key_before_the_first_sound_keeps_the_reply_silent(rig):
    release = asyncio.Event()
    rig.claude.mind = lambda query: (
        [say("Friday it is.")] if "Friday" in query.prompt else [wait(release), say("Too late.")]
    )
    async with rig.run() as j:
        j.say("what day is it?")
        await j.until(lambda: j.claude.asked("what day"))
        await j.silence(0.45)
        j.stop()
        await j.silence(0.2)
        release.set()
        j.say("make it Friday please.", after=0.3)
        await j.until(lambda: "Friday it is." in j.heard)
        assert "late." not in j.heard


async def test_speech_while_a_tool_runs_lets_it_finish_and_keeps_its_result(rig):
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    rig.claude.mind = lambda query: (
        [say("Noted.")]
        if "never mind" in query.prompt
        else [
            use("terminal_run", folder=str(rig.config.paths.wiki_dir)),
            say("The window is open."),
        ]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: rig.mac.ran("do script"))
        j.say("never mind the window.")
        await j.silence(0.45)
        done.set()
        await j.until(lambda: j.claude.asked("never mind") and "Noted." in j.heard)
        held = j.claude.asked("never mind")[-1].holds()
        assert "window 7" in held.lower()
        assert "Interrupted" not in held
        assert len(rig.mac.ran("do script")) == 1


async def test_words_said_as_a_tool_finishes_reach_jarvis(rig):
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    rig.claude.mind = lambda query: (
        [say("Noted.")]
        if "never mind" in query.prompt
        else [
            use("terminal_run", folder=str(rig.config.paths.wiki_dir)),
            say("The window is open."),
        ]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: rig.mac.ran("do script"))
        j.say("never mind the window.")
        await j.until(lambda: not j.room.talking)
        done.set()
        await j.until(lambda: "Noted." in j.heard)


async def test_a_cough_as_a_tool_finishes_lets_the_reply_go_on(rig):
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    rig.claude.mind = lambda query: [
        use("terminal_run", folder=str(rig.config.paths.wiki_dir)),
        say("The window is open."),
    ]
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: rig.mac.ran("do script"))
        await j.silence(0.2)
        j.room.cough(0.4)
        await j.until(lambda: not j.room.talking)
        done.set()
        await j.until(lambda: "The window is open." in j.heard)
        assert len(j.claude.asked()) == 1


async def test_words_before_a_tool_call_held_at_the_gate_stop_it_and_are_answered(rig):
    gate = asyncio.Event()
    rig.mac.rule("do script", "7")
    rig.claude.mind = lambda query: (
        [say("Noted.")]
        if "never mind" in query.prompt
        else [
            say("Opening."),
            wait(gate),
            use("terminal_run", folder=str(rig.config.paths.wiki_dir)),
            say("The window is open."),
        ]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: entered(rig, "answer_speaking"))
        await j.quiet()
        since = len(rig.events)
        j.room.cough(0.6)
        j.say("never mind the window.")
        await j.until(lambda: any(isinstance(e, SpeechStarted) for e in rig.events[since:]))
        gate.set()
        await j.until(lambda: "Noted." in j.heard)
        assert rig.mac.ran("do script") == []
        assert "The window is open." not in j.heard


async def test_a_cough_before_a_tool_call_held_at_the_gate_lets_it_run_once(rig):
    gate = asyncio.Event()
    rig.mac.rule("do script", "7")
    rig.claude.mind = lambda query: [
        say("Opening."),
        wait(gate),
        use("terminal_run", folder=str(rig.config.paths.wiki_dir)),
        say("The window is open."),
    ]
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: entered(rig, "answer_speaking"))
        await j.quiet()
        since = len(rig.events)
        j.room.cough(0.4)
        await j.until(lambda: any(isinstance(e, SpeechStarted) for e in rig.events[since:]))
        gate.set()
        await j.until(lambda: "The window is open." in j.heard)
        assert len(rig.mac.ran("do script")) == 1


async def test_the_stop_key_while_a_tool_runs_lets_it_finish_and_says_nothing_more(rig):
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    rig.claude.mind = lambda query: (
        [say("Yes.")]
        if "again" in query.prompt
        else [use("terminal_run", folder=str(rig.config.paths.wiki_dir)), say("It is open.")]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: rig.mac.ran("do script"))
        j.stop()
        await j.silence(0.2)
        done.set()
        j.say("and again please.", after=0.4)
        await j.until(lambda: "Yes." in j.heard)
        assert "open." not in j.heard
        assert "window 7" in j.claude.asked("again")[-1].holds().lower()


FIRST, SECOND = "Saturn has rings.", "Jupiter has a great red spot that storms for centuries."


@pytest.mark.parametrize(
    ("steps", "cut_at", "kept", "dropped"),
    [
        pytest.param([say(SECOND)], None, [], [SECOND], id="nothing-played"),
        pytest.param([say(FIRST), say(SECOND)], "Jupiter", [FIRST], [SECOND], id="second-cut"),
        pytest.param([say(FIRST), say(SECOND)], "", [FIRST, SECOND], [], id="played-whole"),
    ],
)
async def test_after_a_stop_the_session_holds_what_was_heard(rig, steps, cut_at, kept, dropped):
    gate = asyncio.Event()
    first = [wait(gate), *steps] if cut_at is None else steps
    rig.claude.mind = lambda query: [say("Yes.")] if "next" in query.prompt else list(first)
    async with rig.run() as j:
        j.say("tell me about planets.")
        if cut_at is None:
            await j.until(lambda: j.claude.asked("planets"))
            await j.silence(0.45)
        elif cut_at:
            await j.until(lambda: cut_at in j.room.heard)
        else:
            await j.until(lambda: j.heard.endswith("centuries."))
            await j.quiet()
        j.stop()
        await j.silence(0.2)
        gate.set()
        j.say("what comes next?", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        session = j.claude.asked("next")[-1]
        assert [text for text in session.spoken() if text in (FIRST, SECOND)] == kept
        assert all(text not in session.spoken() for text in dropped)


async def test_after_a_stop_a_finished_tool_stays_and_unheard_speech_leaves(rig):
    gate = asyncio.Event()
    rig.mac.rule("do script", "7")
    rig.claude.mind = lambda query: (
        [say("Yes.")]
        if "next" in query.prompt
        else [use("terminal_run", folder=str(rig.config.paths.wiki_dir)), wait(gate), say(FIRST)]
    )
    async with rig.run() as j:
        j.say("open a terminal there.")
        await j.until(lambda: any(name == "terminal_run" for _, name, *_ in j.claude.results))
        j.stop()
        await j.silence(0.2)
        gate.set()
        j.say("what comes next?", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        session = j.claude.asked("next")[-1]
        assert "window 7" in session.holds().lower()
        assert FIRST not in session.spoken()


async def test_words_for_someone_else_stay_without_a_reply(rig):
    rig.claude.mind = lambda query: [say("Yes.")] if "Jarvis" in query.prompt else [silent()]
    async with rig.run() as j:
        j.say("pass me the salt.")
        await j.until(lambda: j.claude.asked("salt"))
        j.say("Jarvis are you there?", after=0.6)
        await j.until(lambda: "Yes." in j.heard)
        assert j.heard == "Yes."


@pytest.mark.parametrize("writing", [False, True], ids=["written", "writing"])
@pytest.mark.parametrize("kind", ["typed", "news"])
async def test_a_typed_reply_or_news_cut_off_keeps_the_heard_sentence(rig, kind, writing):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)
    gate = asyncio.Event()
    told = [say(FIRST), say(SECOND), *([wait(gate)] if writing else [])]

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif "planets" in query.prompt or "parser" in query.prompt.rsplit("\n", 1)[-1]:
            for step in told:  # noqa: UP028 - a list takes no send()
                yield step
        else:
            yield say("Yes.")

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        await j.quiet()
        if kind == "typed":
            j.type("tell me about planets")
            await j.until(lambda: sum(r[1] == "speak" for r in j.claude.results) == 3)
            await j.silence(0.3)
        else:
            builder.finish("All ninety tests of the parser pass.")
            await j.until(lambda: "Jupiter" in j.room.heard)
        if kind == "typed":
            j.stop()
        j.say("what comes next?", after=0.1)
        await j.until(lambda: j.claude.asked("comes next"))
        spoken = j.claude.asked("comes next")[-1].spoken()
        assert FIRST in spoken
        if kind == "news":
            assert SECOND not in spoken


def entered(rig, state: str) -> bool:
    return any(getattr(e, "new", None) == state for e in rig.events)


async def test_a_cough_between_the_commit_and_the_first_sound_lets_the_reply_sound(
    rig, monkeypatch
):
    spoken = Mouth.synthesize

    def slow(mouth, text, stop):
        stop.wait(0.4)
        yield from spoken(mouth, text, stop)

    monkeypatch.setattr(Mouth, "synthesize", slow)
    rig.claude.mind = lambda query: [say("Friday it is.")]
    async with rig.run() as j:
        j.say("what day is it?")
        await j.until(lambda: entered(rig, "answer_speaking"))
        j.room.cough(0.2)
        await j.until(lambda: "Friday it is." in j.heard, 14)
        assert len(j.claude.asked()) == 1


async def test_a_cough_over_written_news_lets_it_be_written_once(rig):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)
    gate = asyncio.Event()

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        else:
            yield say("The build is done.")
            yield wait(gate)
            yield say("Two tests failed.")

    rig.claude.mind = answer
    async with rig.run() as j:
        j.type("watch the builder")
        await j.until(lambda: "Watching." in j.screen)
        await j.silence(0.3)
        builder.finish("All ninety tests pass.")
        await j.until(lambda: any("build is done" in str(r[2]) for r in j.claude.results))
        await j.silence(0.2)
        j.room.cough(0.2)
        await j.silence(0.3)
        gate.set()
        await j.until(lambda: "Two tests failed." in j.screen, 12)
        assert len(j.claude.asked("ninety tests")) == 1
