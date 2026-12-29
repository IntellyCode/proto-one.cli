"""One reply, whatever starts it: one id on what it shows and records, and his words kept."""

import asyncio

import pytest
from loguru import logger

from jarvis.contracts import ClauseStarted, ToolAnswered, ToolCalled
from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import lose, say, silent, use, wait, write

REPORT = "All ninety tests of the parser pass."
STORY = "Once upon a time " + " ".join(f"step{i}" for i in range(40)) + "."


def spoken_ids(rig) -> dict[str, str]:
    """The words shown or played under each id the clause events carry."""
    texts: dict[str, list[str]] = {}
    for event in rig.events:
        if isinstance(event, ClauseStarted):
            texts.setdefault(event.utterance_id, []).append(event.text)
    return {utterance_id: " ".join(words) for utterance_id, words in texts.items()}


def replies(j) -> list[dict]:
    """The stored assistant turns."""
    return [row for row in j.records() if row["speaker"] == "assistant"]


def tool_ids(rig, kind) -> list[str]:
    return [event.reply_id for event in rig.events if isinstance(event, kind)]


@pytest.mark.parametrize("origin", ["spoken", "typed", "typed over", "news"])
async def test_all_of_one_reply_carries_one_id_and_two_replies_carry_two(rig, origin):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)

    def mind(query):
        said = query.prompt.rsplit("\n", 1)[-1]
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif REPORT in query.prompt:
            yield use("list_intentions")
            yield say("Your builder is done.")
        else:
            yield use("list_intentions")
            yield say(STORY if "first" in said else "Noon it is.")

    rig.claude.mind = mind
    async with rig.run("text" if origin == "typed" else "voice") as j:
        if origin == "typed":
            j.type("the first thing")
            await j.turns_reach(2)
            j.type("the second thing")
        elif origin == "news":
            j.say("watch the builder.")
            await j.turns_reach(2)
            await j.quiet()
            builder.finish(REPORT)
        else:
            j.say("tell me the first thing.")
            if origin == "typed over":
                await j.until(lambda: "step3" in j.room.heard)
                j.type("the second thing")
            else:
                await j.turns_reach(2)
                await j.quiet()
                j.say("and the second thing?", after=0.3)
        await j.until(lambda: len(replies(j)) == 2)
        if origin != "typed":
            await j.quiet()
        recorded = {row["utterance_id"]: row["text"] for row in replies(j)}
        assert len(recorded) == 2 and None not in recorded
        shown = spoken_ids(rig)
        heard = {key: text.removesuffix("…").split() for key, text in recorded.items()}
        assert {key: shown[key].split()[: len(words)] for key, words in heard.items()} == heard
        cut = [key for key, text in recorded.items() if shown[key].split() != text.split()]
        assert shown.keys() == recorded.keys() and len(cut) == (origin == "typed over")
        assert tool_ids(rig, ToolCalled) == list(recorded)
        assert tool_ids(rig, ToolAnswered) == list(recorded)


@pytest.mark.parametrize("mode", ["voice", "text"])
@pytest.mark.parametrize("failure", ["usage", "connection", "midway"])
async def test_the_failure_line_is_part_of_the_reply_and_its_record(rig, mode, failure):
    rig.claude.mind = lambda query: (
        [say("Half of it."), lose()] if failure == "midway" else [say("Never.")]
    )
    async with rig.run(mode) as j:
        rig.claude.spent = failure == "usage"
        rig.claude.unreachable = failure == "connection"
        if mode == "voice":
            j.say("what is the time?")
        else:
            j.type("what is the time?")
        await j.until(lambda: replies(j))
        if mode == "voice":
            await j.quiet()
        [reply] = replies(j)
        [(reply_id, shown)] = spoken_ids(rig).items()
        assert reply["utterance_id"] == reply_id
        assert reply["text"].split() == shown.split()
        assert shown
        if failure == "midway":
            assert shown.startswith("Half of it.") and len(shown.split()) > 3
        assert len(replies(j)) == 1


@pytest.mark.parametrize("mode", ["voice", "text"])
async def test_a_failed_write_of_his_turn_is_logged_and_the_reply_still_sounds(rig, mode):
    async def fail():
        raise OSError("disk full")

    errors: list[str] = []
    rig.claude.mind = lambda query: [say("Noon it is.")]
    async with rig.run(mode) as j:
        sink = logger.add(errors.append, level="ERROR")
        rig.faults["user_write"] = fail
        if mode == "voice":
            j.say("when is lunch?")
        else:
            j.type("when is lunch?")
        await j.until(lambda: replies(j))
        if mode == "voice":
            await j.quiet()
        logger.remove(sink)
        assert "Noon it is." in (j.heard if mode == "voice" else j.screen)
        assert j.turns() == [("assistant", "Noon it is.")]
        assert any("disk full" in error for error in errors)


async def test_a_stop_while_his_typed_line_is_being_written_keeps_his_words(rig):
    writing, written, never = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def hold():
        writing.set()
        await written.wait()

    rig.claude.mind = lambda query: (
        [say("Yes.")] if "next" in query.prompt else [wait(never), say("Too late.")]
    )
    async with rig.run("text") as j:
        rig.faults["user_write"] = hold
        j.type("remember the milk")
        await j.until(writing.is_set)
        j.stop()
        await asyncio.wait_for(_stopped(rig), 5)
        written.set()
        j.type("what comes next?")
        await j.until(lambda: "Yes." in j.screen)
        session = j.claude.asked("next")[-1]
        assert session.holds().count("remember the milk") == 1
        assert "late." not in j.screen


async def _stopped(rig):
    """Returns once the turn state has left the reply."""
    while not any(getattr(e, "new", None) == "idle" for e in rig.events):
        await asyncio.sleep(0.01)


async def test_a_reply_cut_after_a_handover_keeps_the_words_he_heard(rig):
    rig.set(responder={"handover_at": 100, "force_at": 1_000_000, "carry_verbatim": 1})
    summarised = asyncio.Event()

    def passes(query):
        if "Summary so far" in query.prompt:
            yield wait(summarised)
            yield write("They greeted.")
        else:
            yield write("NOTHING NEW")

    def mind(query):
        if "single word" in query.prompt:
            yield write("ready")
        elif "story" in query.prompt.rsplit("]: ", 1)[-1]:
            yield say(STORY)
        elif "next" in query.prompt:
            yield say("Yes.")
        else:
            yield silent() if "[Status]" in query.prompt else say("Hi.")

    rig.claude.passes, rig.claude.mind = passes, mind
    async with rig.run() as j:
        rig.claude.context_tokens = 200
        j.say("hello there.")
        await j.until(lambda: "Hi." in j.heard)
        await j.quiet()
        rig.claude.context_tokens = None
        first = next(c for c in j.claude.clients if c.kind == "system1")
        j.say("tell me a story.", after=0.4)
        await j.until(lambda: "step3" in j.room.heard)
        summarised.set()
        await j.until(lambda: not first.connected)
        assert "step39." not in j.room.heard
        j.stop()
        await j.until(lambda: len(replies(j)) == 2)
        j.say("what comes next?", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        query = j.claude.asked("next")[-1]
        heard = replies(j)[1]["text"].rstrip("…")
        assert heard.startswith("Once upon a time") and len(heard.split()) < 40
        assert f"[Said aloud]: {heard}\n" in query.prompt
        assert query.prompt.count("Once upon a time") == 1
