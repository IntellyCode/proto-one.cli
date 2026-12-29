"""News for the owner reaches him once: sessions, agents and reminders."""

import asyncio
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime

import pytest

from jarvis.memory.migrations.to_19 import SCHEMA as VERSION_19
from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import lose, say, silent, use, wait, write

REPORT = "All ninety tests of the parser pass."
NEWS = "Your builder is done."
TOLD = "Your builder is done, and " + " ".join(f"point{i}" for i in range(40)) + "."
STORY = "Once upon a time " + " ".join(f"step{i}" for i in range(30)) + "."
LONG = "here is a rather long thought of mine about the weather and the lunch we had"


@pytest.fixture
def builder(rig) -> ClaudeCodeSession:
    return ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)


def mind(telling: str = NEWS):
    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif REPORT in query.prompt:
            yield say(telling)
        elif "Person" in query.prompt or "[Typed]" in query.prompt:
            yield say("Yes.")
        else:
            yield silent()

    return answer


def told(rig, line: str = REPORT) -> list:
    """The queries whose message carried `line` to System 1."""
    return [query for query in rig.claude.asked() if line in query.prompt]


def kept(query, line: str = REPORT) -> int:
    """How often the session that answered `query` holds `line`."""
    return "\n".join(query.users()).count(line)


async def watching(j):
    j.say("watch the builder.")
    await j.until(lambda: "Watching." in j.heard)
    await j.quiet()


async def halfway(j, words: str, after: float = 0.0):
    """Speaks `words` and returns while the second half is still to come."""
    j.say(words, after)
    half = len(j.room.pending) // 2
    await j.until(lambda: len(j.room.pending) < half)


def trouble(rig, text: str) -> int:
    """How many connection lines `text` holds."""
    return sum(text.count(line.split(",")[0]) for line in rig.config.responder.connection_line)


def rows(rig, sql: str, *values) -> list:
    connection = sqlite3.connect(rig.config.paths.data_dir / "jarvis.db")
    try:
        with connection:
            return connection.execute(sql, values).fetchall()
    finally:
        connection.close()


async def test_a_finished_session_is_told_once_when_the_floor_is_free(rig, builder):
    rig.claude.mind = mind()
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        j.say("thank you.", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        assert len(told(rig)) == 1
        assert j.heard.count("done.") == 1


async def test_news_talked_over_is_told_once(rig, builder):
    rig.set(audio={"echo_cancel": True})
    rig.claude.mind = mind(TOLD)
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: "point3" in j.room.heard)
        j.say("hold on what is the time?")
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        j.say("thank you.", after=0.3)
        await j.until(lambda: j.heard.count("Yes.") == 2)
        assert len(told(rig)) == 1
        assert j.heard.count("builder is done,") == 1
        assert kept(rig.claude.asked("thank you")[-1]) == 1


async def test_news_rides_with_his_words_when_he_speaks_first(rig, builder):
    rig.claude.mind = mind()
    async with rig.run() as j:
        await watching(j)
        await halfway(j, LONG)
        builder.finish(REPORT)
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        j.say("thank you.", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        assert len(told(rig)) == 1
        assert "lunch" in told(rig)[0].prompt
        assert kept(rig.claude.asked("thank you")[-1]) == 1


async def test_a_turn_he_cuts_has_told_its_news(rig, builder):
    rig.set(audio={"echo_cancel": True})
    rig.claude.mind = mind(TOLD)
    async with rig.run() as j:
        await watching(j)
        await halfway(j, LONG)
        builder.finish(REPORT)
        await j.until(lambda: "point3" in j.room.heard)
        j.say("hold on what is the time?")
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        await j.silence(1.5)
        assert len(told(rig)) == 1
        assert kept(rig.claude.asked("time")[-1]) == 1


async def test_news_of_a_replaced_draft_goes_with_the_next_and_is_kept_once(rig, builder):
    rig.claude.mind = lambda query: (
        list(mind()(query)) if "proceed" in query.prompt or "watch" in query.prompt else [silent()]
    )
    async with rig.run() as j:
        await watching(j)
        await halfway(j, LONG)
        builder.finish(REPORT)
        j.say("and I would like you to proceed.", after=0.5)
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        assert len(told(rig)) == 2, "both drafts carry the news"
        assert kept(told(rig)[-1]) == 1
        j.say("proceed now.", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        assert kept(rig.claude.asked("proceed now")[-1]) == 1
        assert len(told(rig)) == 2


def held_back(gate, telling: str = NEWS):
    """A mind whose own turn about the report waits for `gate`."""

    def answer(query):
        if REPORT in query.prompt and "time" not in query.prompt:
            yield wait(gate)
            yield say(telling)
        else:
            yield from mind(telling)(query)

    return answer


async def test_news_he_speaks_ahead_of_rides_with_his_words_once(rig, builder):
    gate = asyncio.Event()
    rig.claude.mind = held_back(gate)
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: told(rig))
        j.say("what is the time?")
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        answered = told(rig)[-1]
        assert "time" in answered.prompt
        assert kept(answered) == 1
        assert "unheard" not in answered.holds()
        j.say("thank you.", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        assert len(told(rig)) == 2
        assert kept(rig.claude.asked("thank you")[-1]) == 1


async def test_the_stop_key_before_the_first_sound_leaves_news_for_his_next_words(rig, builder):
    gate = asyncio.Event()
    rig.claude.mind = held_back(gate)
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: told(rig))
        j.stop()
        await j.silence(0.4)
        assert NEWS not in j.heard
        j.say("what is the time?")
        await j.until(lambda: NEWS in j.heard)
        assert kept(told(rig)[-1]) == 1


async def test_a_tool_that_ran_stays_when_he_speaks_ahead_of_the_news(rig, builder):
    gate = asyncio.Event()

    def answer(query):
        if REPORT in query.prompt and "time" not in query.prompt:
            yield use("list_intentions")
            yield wait(gate)
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: any(name == "list_intentions" for _, name, *_ in j.claude.results))
        j.say("what is the time?")
        await j.until(lambda: NEWS in j.heard)
        answered = told(rig)[-1]
        assert "time" in answered.prompt
        assert "list_intentions" in answered.holds()


@pytest.mark.parametrize("how", ["unreachable", "lost"])
async def test_a_failed_query_is_said_once_and_the_news_follows_the_connection(rig, builder, how):
    down = [True]

    def answer(query):
        if REPORT in query.prompt and down[0]:
            yield lose()
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        down[0] = how == "lost"
        rig.claude.unreachable = how == "unreachable"
        builder.finish(REPORT)
        await j.until(lambda: trouble(rig, j.heard))
        await j.quiet()
        turns = len(j.turns())
        await j.silence(2.5)
        assert trouble(rig, j.heard) == 1
        assert len(j.turns()) == turns
        down[0] = rig.claude.unreachable = False
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        await j.silence(1.5)
        assert j.heard.count(NEWS) == 1
        assert kept(told(rig)[-1]) == 1


async def test_spent_usage_is_said_once_and_the_news_follows_it(rig, builder):
    rig.set(usage={"probe_min_interval_s": 0.3, "probe_max_interval_s": 0.3})
    rig.claude.mind = mind()
    line = rig.config.usage.pause_line_unknown.split("{")[0].strip() or "usage"
    async with rig.run() as j:
        await watching(j)
        rig.claude.spent = True
        heard = len(j.room.heard)
        builder.finish(REPORT)
        await j.until(lambda: len(j.room.heard) > heard)
        await j.quiet()
        refusal = " ".join(j.room.heard[heard:])
        assert line.split()[0] in refusal
        turns = len(j.turns())
        await j.silence(2.5)
        assert " ".join(j.room.heard[heard:]) == refusal
        assert len(j.turns()) == turns
        rig.claude.spent = False
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        await j.silence(1.5)
        assert j.heard.count(NEWS) == 1
        assert len(told(rig)) == 1


async def test_waiting_news_is_told_once_over_restarts(rig, builder):
    rig.claude.mind = mind()
    async with rig.run() as j:
        await watching(j)
        rig.claude.unreachable = True
        builder.finish(REPORT)
        await j.until(lambda: trouble(rig, j.heard))
    rig.claude.unreachable = False
    async with rig.run() as j:
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
    for _ in range(3):
        async with rig.run() as j:
            await j.silence(1.0)
            assert not j.heard
    assert len(told(rig)) == 1


async def test_news_he_speaks_ahead_of_after_a_restart_rides_with_his_words(rig, builder):
    gate = asyncio.Event()
    rig.claude.mind = held_back(gate)
    async with rig.run() as j:
        await watching(j)
        rig.claude.unreachable = True
        builder.finish(REPORT)
        await j.until(lambda: trouble(rig, j.heard))
    rig.claude.unreachable = False
    async with rig.run() as j:
        await j.until(lambda: told(rig))
        j.say("what is the time?")
        await j.until(lambda: NEWS in j.heard)
        assert "time" in told(rig)[-1].prompt
        assert kept(told(rig)[-1]) == 1


async def test_the_rows_of_earlier_runs_stay_told(rig):
    rig.claude.mind = mind()
    now = time.time()
    database = rig.config.paths.data_dir / "jarvis.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript(f"{VERSION_19}PRAGMA user_version = 19;")
    for n, outcome in enumerate(["deferred", "accepted", "refused", "expired", "delivered"]):
        line = f"[Agent old] finished: old report {n}"
        rows(
            rig,
            "INSERT INTO proposals (proposal_id, source, source_ref, priority, instruction, "
            "created_ts, expires_ts, outcome, resolved_ts) "
            "VALUES (?, 'agent', ?, 2, ?, ?, ?, ?, ?)",
            f"Q-{n}",
            f"agent@{n}:abcd1234",
            json.dumps({"kind": "agent", "lines": [line], "source_ref": f"agent@{n}"}),
            now - 60,
            now + 86_400,
            outcome,
            now - 30,
        )
    async with rig.run() as j:
        await j.silence(1.5)
        assert not j.heard
    assert not rig.claude.asked("old report")


def scout(query):
    """A mind that starts agents and tells what they report."""
    if "start the scout" in query.prompt:
        yield use("agent_start", task="count the files", title="Count", name="scout")
        yield say("Started.")
    elif "ask it again" in query.prompt:
        yield use("agent_message", agent="scout", text="once more")
        yield say("Asked.")
    elif "start two" in query.prompt:
        yield use("agent_start", task="count the files", title="Count", name="scout")
        yield use("agent_start", task="count the folders", title="Folders", name="clerk")
        yield say("Started.")
    elif "[Agent" in query.prompt:
        yield say("The scout is back.")
    elif "story" in query.prompt:
        yield say(STORY)
    else:
        yield silent()


async def test_two_equal_reports_of_one_agent_are_two_pieces_of_news(rig):
    rig.claude.mind = scout
    rig.claude.agent = lambda query: [write("Same report.")]
    line = "[Agent scout]: finished: Same report."
    async with rig.run() as j:
        j.say("start the scout.")
        await j.until(lambda: j.heard.count("back.") == 1)
        await j.quiet()
        j.say("ask it again.", after=0.3)
        await j.until(lambda: j.heard.count("back.") == 2)
        assert len(told(rig, line)) == 2


async def test_two_pieces_of_news_waiting_are_told_in_one_turn(rig):
    release = asyncio.Event()
    rig.claude.mind = scout
    rig.claude.agent = lambda query: [wait(release), write("All counted.")]
    async with rig.run() as j:
        j.say("start two counts.")
        await j.until(lambda: "Started." in j.heard)
        await j.quiet()
        j.say("tell me a story.", after=0.3)
        await j.until(lambda: "step3" in j.room.heard)
        release.set()
        await j.until(lambda: "back." in j.heard)
        await j.quiet()
        await j.silence(1.0)
        [query] = told(rig, "[Agent")
        assert "[Agent scout]: finished" in query.prompt
        assert "[Agent clerk]: finished" in query.prompt


async def test_a_failed_agent_reaches_system_1(rig):
    rig.claude.mind = scout
    rig.claude.agent = lambda query: [lose()]
    async with rig.run() as j:
        j.say("start the scout.")
        await j.until(lambda: "back." in j.heard)
        assert len(told(rig, "[Agent scout]: failed: ")) == 1


DUE = "a reminder you held is due: stretch your legs"


def reminding(at: str):
    def answer(query):
        if "remind me" in query.prompt:
            yield use("hold_intention", text="stretch your legs", at=at)
            yield say("Held.")
        elif DUE in query.prompt:
            yield say("Time to stretch.")
        else:
            yield silent()

    return answer


async def test_a_due_reminder_is_told_once_and_closed(rig):
    at = datetime.fromtimestamp(time.time() + 3).isoformat(timespec="seconds")
    rig.set(time={"timezone": None})
    rig.claude.mind = reminding(at)
    async with rig.run() as j:
        j.say("remind me to stretch.")
        await j.until(lambda: "Held." in j.heard)
        await j.until(lambda: "stretch." in j.room.heard)
        await j.until(lambda: rows(rig, "SELECT status FROM intentions") == [("done",)])
        await j.quiet()
        await j.silence(1.0)
        assert len(told(rig, DUE)) == 1
        assert "it was due" not in told(rig, DUE)[0].prompt


async def test_a_reminder_due_while_jarvis_was_off_says_its_time(rig):
    rig.claude.mind = reminding("")
    async with rig.run():
        pass
    rows(
        rig,
        "INSERT INTO intentions (intention_id, text, due_ts, status, created_ts) "
        "VALUES ('I-1', 'stretch your legs', ?, 'open', ?)",
        time.time() - 3600,
        time.time() - 7200,
    )
    async with rig.run() as j:
        await j.until(lambda: "stretch." in j.room.heard)
        await j.until(lambda: rows(rig, "SELECT status FROM intentions") == [("done",)])
        await j.quiet()
        await j.silence(1.0)
        [query] = told(rig, DUE)
        assert "before you last started" in query.prompt


async def test_news_is_spoken_while_jarvis_is_muted(rig, builder):
    def answer(query):
        if "stop listening" in query.prompt:
            yield use("mute")
            yield say("Muted.")
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        j.say("stop listening please.", after=0.3)
        await j.until(lambda: "Muted." in j.heard)
        await j.quiet()
        builder.finish(REPORT)
        await j.until(lambda: NEWS in j.heard)


async def test_news_told_off_the_record_is_recorded_off_the_record(rig, builder):
    def answer(query):
        if "off the record" in query.prompt:
            yield use("off_record", on=True)
            yield say("Off the record.")
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        j.say("go off the record.", after=0.3)
        await j.until(lambda: "record." in j.room.heard)
        await j.quiet()
        builder.finish(REPORT)
        await j.until(lambda: NEWS in j.heard)
        await j.until(lambda: j.turns()[-1] == ("assistant", NEWS))
        assert j.records()[-1]["off_record"]


async def test_news_heard_before_the_connection_drops_is_told(rig, builder):
    down = [True]

    def answer(query):
        yield from mind()(query)
        if REPORT in query.prompt and down[0]:
            yield lose()

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        down[0] = False
        await j.silence(2.5)
        assert j.heard.count(NEWS) == 1


async def test_news_cut_by_quitting_stays_told(rig, builder):
    rig.claude.mind = mind(TOLD)
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: "point3" in j.room.heard)
    async with rig.run() as j:
        await j.silence(1.5)
        assert "point0" not in j.heard


async def test_news_unheard_after_a_tool_ran_is_told_after_he_goes_on(rig, builder):
    gate = asyncio.Event()

    def answer(query):
        if REPORT in query.prompt and "again" not in query.prompt:
            yield use("list_intentions")
            yield wait(gate)
            yield say("Never heard.")
        elif REPORT in query.prompt:
            yield say(NEWS)
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        await halfway(j, LONG)
        builder.finish(REPORT)
        await j.until(lambda: any(r[1] == "list_intentions" for r in j.claude.results))
        j.say("and tell me again.", after=0.3)
        await j.until(lambda: j.claude.asked("again"))
        await j.quiet()
        await j.silence(2)
        assert NEWS in j.heard


async def test_a_cough_ahead_of_the_news_leaves_it_told_once(rig, builder):
    rig.set(turns={"silent_close_s": 1.0})
    gate = asyncio.Event()
    rig.claude.mind = held_back(gate)
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: told(rig))
        j.room.cough()
        gate.set()
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        await j.silence(1.5)
        assert j.heard.count(NEWS) == 1
        assert kept(told(rig)[-1]) == 1


@pytest.mark.parametrize("line", ["Jarvis what is the time?", "check the oven"])
async def test_a_typed_line_over_news_without_sound_carries_it_once(rig, builder, line):
    gate = asyncio.Event()

    def answer(query):
        if REPORT in query.prompt and "[Typed]" not in query.prompt:
            yield wait(gate)
            yield say(NEWS)
        else:
            yield from mind()(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: told(rig))
        j.type(line)
        await j.silence(0.3)
        gate.set()
        word = line.split()[-1]
        await j.until(lambda: j.claude.asked(word))
        await j.silence(1.5)
        assert kept(j.claude.asked(word)[-1]) == 1


async def test_spoken_news_a_typed_line_cuts_is_recorded_as_spoken(rig, builder):
    long = "One two three " + " ".join(f"step{i}" for i in range(40)) + "."

    def answer(query):
        if "what day" in query.prompt.rsplit("\n", 1)[-1]:
            yield say("Friday it is.")
        else:
            yield from mind(long)(query)

    rig.claude.mind = answer
    async with rig.run() as j:
        await watching(j)
        builder.finish(REPORT)
        await j.until(lambda: "step3" in j.room.heard)
        j.type("what day is it")
        await j.until(lambda: "Friday it is." in j.screen)
        await j.turns_reach(5)
        row = next(row for row in j.records() if row["text"].startswith("One two"))
        assert row["channel"] == "voice"
