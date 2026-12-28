"""What Jarvis's memory of the talk holds after a handover, a lost connection or a cut."""

import asyncio
from pathlib import Path

from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import lose, say, silent, use, wait, write

REPORT = "All ninety tests of the parser pass."
NEWS = "Your builder is done."
TOLD = "Your builder is done, and " + " ".join(f"point{i}" for i in range(40)) + "."


def builder(rig) -> ClaudeCodeSession:
    return ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)


def mind(news=None):
    """Watches the builder, gives the time of lunch and answers the report with `news`."""

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif "single word" in query.prompt:
            yield write("ready")
        elif REPORT in query.prompt and not query.prompt.rsplit("\n", 1)[-1].startswith("[Person"):
            for step in news or [say(NEWS)]:  # noqa: UP028 - a list takes no send()
                yield step
        elif "lunch" in query.prompt.rsplit("]: ", 1)[-1]:
            yield say("At noon.")
        elif "Person" in query.prompt or "[Typed]" in query.prompt:
            yield say("Yes.")
        else:
            yield silent()

    return answer


def known(query) -> str:
    """All that System 1 has: its system prompt file, its transcript and the message."""
    prompt = Path(query.client.options.system_prompt["path"]).read_text()
    return prompt + query.holds() + query.text


def handing_over(rig, summarised: asyncio.Event):
    """Has the first reply start a handover whose summary waits for `summarised`."""
    rig.set(responder={"handover_at": 100, "force_at": 1_000_000, "carry_verbatim": 1})

    def passes(query):
        if "Summary so far" in query.prompt:
            yield wait(summarised)
            yield write("They greeted.")
        else:
            yield write("NOTHING NEW")

    rig.claude.passes = passes


async def greeted(j, rig, line: str = "hello there."):
    """One reply whose context size starts the handover."""
    rig.claude.context_tokens = 200
    j.say(line)
    await j.until(lambda: "Yes." in j.heard, 15)
    await j.quiet()
    rig.claude.context_tokens = None


async def lunch_during_the_summary(j, summarised: asyncio.Event):
    """An exchange on the old session, then the swap, so the new one has it to catch up on."""
    first = next(c for c in j.claude.clients if c.kind == "system1")
    j.say("when is lunch?", after=0.4)
    await j.until(lambda: "At noon." in j.heard)
    await j.quiet()
    summarised.set()
    await j.until(lambda: not first.connected)


async def watching(j):
    j.say("watch the builder.")
    await j.until(lambda: "Watching." in j.heard)
    await j.quiet()


async def test_a_handover_between_a_finished_draft_and_its_commit_carries_his_line(rig):
    rig.set(turns={"commit_silence_s": 1.5})
    summarised, committed = asyncio.Event(), asyncio.Event()
    handing_over(rig, summarised)
    base = mind()
    rig.claude.mind = lambda query: (
        [say("Yes."), wait(committed)] if "hello" in query.prompt else base(query)
    )
    async with rig.run() as j:
        rig.claude.context_tokens = 200
        j.say("hello there.")
        await j.until(lambda: "Yes." in j.heard)
        committed.set()
        await j.turns_reach(2)
        await j.quiet()
        rig.claude.context_tokens = None
        first = next(c for c in rig.claude.clients if c.kind == "system1")
        assert first.connected, "the summary is still being written"
        j.say("when is lunch?")
        await j.until(lambda: any("noon" in str(r[2]) for r in j.claude.results))
        summarised.set()
        await j.until(lambda: not first.connected)
        assert len(j.turns()) == 2, "the swap came before the commit"
        await j.turns_reach(4)
        await j.quiet()
        j.say("thank you.", after=0.4)
        await j.until(lambda: j.claude.asked("thank you"))
        assert "when is lunch?" in known(j.claude.asked("thank you")[-1])


async def test_catch_up_lines_survive_news_he_speaks_ahead_of(rig):
    summarised, gate = asyncio.Event(), asyncio.Event()
    handing_over(rig, summarised)
    watched = builder(rig)
    rig.claude.mind = mind((wait(gate), say(NEWS)))
    async with rig.run() as j:
        rig.claude.context_tokens = 200
        await watching(j)
        rig.claude.context_tokens = None
        await lunch_during_the_summary(j, summarised)
        watched.finish(REPORT)
        await j.until(lambda: j.claude.asked(REPORT))
        assert "when is lunch?" in known(j.claude.asked(REPORT)[-1])
        j.say("what is the time?")
        await j.until(lambda: j.claude.asked("the time"))
        assert "when is lunch?" in known(j.claude.asked("the time")[-1])


async def test_catch_up_lines_of_a_draft_that_loses_the_connection_arrive_once(rig):
    rig.set(turns={"commit_silence_s": 1.2})
    summarised = asyncio.Event()
    handing_over(rig, summarised)
    rig.set(responder={"carry_verbatim": 50})
    base = mind()
    rig.claude.mind = lambda query: (
        [lose()] if "floor" in query.prompt and "please" not in query.prompt else base(query)
    )
    async with rig.run() as j:
        await greeted(j, rig, "hello there " + " ".join(["indeed"] * 35) + ".")
        await lunch_during_the_summary(j, summarised)
        j.say("on the second floor", after=0.4)
        await j.until(lambda: j.claude.asked("floor"))
        j.say("book it please.", after=0.1)
        await j.until(lambda: j.claude.asked("please"))
        query = j.claude.asked("please")[-1]
        prompt = Path(query.client.options.system_prompt["path"]).read_text()
        assert (prompt + query.holds()).count("when is lunch?") == 1


async def test_lines_after_news_talked_over_keep_to_what_was_heard(rig):
    rig.set(audio={"echo_cancel": True})
    watched = builder(rig)
    base = mind((say(TOLD),))
    rig.claude.mind = lambda query: (
        [lose()] if "break" in query.prompt.rsplit("]: ", 1)[-1] else base(query)
    )
    async with rig.run() as j:
        await watching(j)
        watched.finish(REPORT)
        await j.until(lambda: "point3" in j.room.heard)
        j.say("hold on what is the time?")
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        j.say("break it.", after=0.4)
        await j.until(lambda: len(j.claude.asked("break it")) == 1)
        await j.silence(2)
        await j.quiet()
        j.say("thank you.", after=0.4)
        await j.until(lambda: j.claude.asked("thank you"))
        have = known(j.claude.asked("thank you")[-1])
        assert REPORT in have
        assert "point39" not in have


async def test_words_said_while_usage_is_spent_reach_the_next_session(rig):
    rig.set(usage={"probe_min_interval_s": 0.3, "probe_max_interval_s": 0.3})
    rig.claude.mind = mind()
    async with rig.run() as j:
        j.say("hello there.")
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        rig.claude.spent = True
        for line in ["first thing is red.", "second thing is blue."]:
            heard = len(j.room.heard)
            j.say(line)
            await j.until(lambda heard=heard: len(j.room.heard) > heard)
            await j.quiet()
        rig.claude.spent = False
        await j.silence(1.5)
        j.say("thank you.", after=0.4)
        await j.until(lambda: j.claude.asked("thank you"))
        have = known(j.claude.asked("thank you")[-1])
        assert "red" in have
        assert "blue" in have


async def test_words_of_a_turn_cancelled_before_its_query_go_with_his_typed_line(rig):
    rig.set(turns={"silent_close_s": 0.6})
    release, held = asyncio.Event(), asyncio.Event()

    async def hold():
        if not held.is_set():
            held.set()
            await release.wait()

    rig.claude.mind = mind()
    async with rig.run() as j:
        rig.claude.before_query = hold
        j.say("the red folder goes first.")
        await j.until(lambda: len(j.turns()) == 1)
        j.stop()
        await j.silence(0.2)
        release.set()
        assert not j.claude.asked()
        j.type("what did I say?")
        await j.until(lambda: j.claude.asked("did I say"))
        assert "red folder" in known(j.claude.asked("did I say")[-1])
