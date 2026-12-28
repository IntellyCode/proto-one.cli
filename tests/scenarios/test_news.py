"""News from the owner's Claude Code sessions reaches him once."""

import pytest

from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import say, silent, use

REPORT = "All ninety tests of the parser pass."
TOLD = "Your builder is done, and " + " ".join(f"point{i}" for i in range(40)) + "."


@pytest.fixture
def builder(rig) -> ClaudeCodeSession:
    return ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)


def mind(telling: str):
    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif REPORT in query.text:
            yield say(telling)
        elif "Person" in query.prompt:
            yield say("Yes.")
        else:
            yield silent()

    return answer


def told(rig) -> list:
    """The queries that carried the report to System 1."""
    return [query for query in rig.claude.asked() if REPORT in query.text]


async def test_a_finished_session_is_told_once_when_the_floor_is_free(rig, builder):
    rig.claude.mind = mind("Your builder is done.")
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        builder.finish(REPORT)
        await j.until(lambda: "Your builder is done." in j.heard)
        await j.quiet()
        j.say("thank you.", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        assert len(told(rig)) == 1
        assert j.heard.count("done.") == 1


async def test_news_talked_over_is_told_once(rig, builder):
    rig.set(audio={"echo_cancel": True})
    rig.claude.mind = mind(TOLD)
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        builder.finish(REPORT)
        await j.until(lambda: "point3" in j.room.heard)
        j.say("hold on what is the time?")
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        j.say("thank you.", after=0.3)
        await j.until(lambda: j.heard.count("Yes.") == 2)
        assert len(told(rig)) == 1
        assert j.heard.count("builder is done,") == 1
