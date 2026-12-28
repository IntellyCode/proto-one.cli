"""He keeps talking, or stops Jarvis: the session holds only what really happened."""

import asyncio
from pathlib import Path

import pytest
from claude_agent_sdk import CLIConnectionError

from tests.rig.claude_code import ClaudeCodeSession
from tests.rig.steps import say, use, wait

REPORT = "All ninety tests of the parser pass."
NEWS = "Your builder is done."
LONG = "here is a rather long thought of mine about the weather and the lunch we had"


@pytest.fixture
def rig(rig):
    rig.set(turns={"commit_silence_s": 1.2})
    return rig


def mind(gate: asyncio.Event | None = None, first: str = "Which day?"):
    """Answers "please" at once; every earlier draft says `first`, then waits for `gate`."""

    def answer(query):
        said = query.prompt.rsplit("]: ", 1)[-1]
        if "hello" in said:
            yield say("Hi.")
        elif "please" in said:
            yield say("Booked.")
        else:
            if first:
                yield say(first)
            if gate is not None:
                yield wait(gate)

    return answer


async def greeted(j):
    """One committed turn, so the session holds a point to rewind to."""
    j.say("hello there.")
    await j.until(lambda: "Hi." in j.heard)
    await j.quiet()


async def answered(j, word: str = "please"):
    """The query that carried `word`, once its reply was heard."""
    await j.until(lambda: "Booked." in j.heard)
    return j.claude.asked(word)[-1]


def holds_only_what_happened(query, messages: int, *gone: str):
    """Asserts the session of `query` holds `messages` messages and none of `gone`."""
    assert len(query.users()) == messages, query.users()
    held = query.holds() + query.text
    assert [text for text in ("[Listening]", *gone) if text in held] == []


async def test_he_resumes_before_the_drafts_query_was_sent(rig):
    held, release = asyncio.Event(), asyncio.Event()

    async def hold():
        if not held.is_set():
            held.set()
            await release.wait()

    rig.claude.mind = mind()
    async with rig.run() as j:
        rig.claude.before_query = hold
        j.say("Book the lab")
        await j.until(held.is_set)
        j.say("on the second floor for Thursday please.", after=0.2)
        half = len(j.room.pending) // 2
        await j.until(lambda: len(j.room.pending) < half)
        release.set()
        query = await answered(j)
        holds_only_what_happened(query, 1, "Which day?")
        assert "Book the lab" in query.prompt


@pytest.mark.parametrize(
    ("pieces", "finished"),
    [
        pytest.param(["Book the lab", "for Thursday please."], False, id="while-it-writes"),
        pytest.param(["Book the lab", "for Thursday please."], True, id="after-it-wrote"),
        pytest.param(
            ["Book the big lab", "up on floor two", "on Monday at noon", "no Thursday please."],
            False,
            id="thrice",
        ),
    ],
)
async def test_he_resumes_over_a_draft(rig, pieces, finished):
    gate = asyncio.Event()
    rig.claude.mind = mind(None if finished else gate)
    async with rig.run() as j:
        await greeted(j)
        for number, piece in enumerate(pieces[:-1], 1):
            j.say(piece)
            await j.until(lambda count=1 + number: len(j.claude.asked()) == count)
            if finished:
                await j.until(lambda count=1 + number: len(j.claude.results) == count)
        j.say(pieces[-1])
        query = await answered(j)
        holds_only_what_happened(query, 2, "Which day?")
        assert [query.prompt.count(piece.split(".")[0]) for piece in pieces] == [1] * len(pieces)


@pytest.mark.parametrize("noise", ["cough", "nothing"])
async def test_a_sound_without_words_keeps_the_draft(rig, noise):
    gate = asyncio.Event()
    rig.claude.mind = mind(gate, first="")
    async with rig.run() as j:
        await greeted(j)
        j.say("what day is it?")
        await j.until(lambda: len(j.claude.asked()) == 2)
        if noise == "cough":
            await j.silence(0.2)
            j.room.cough()
        await j.silence(0.5)
        rig.claude.mind = mind()
        gate.set()
        await j.turns_reach(3)
        assert len(j.claude.asked()) == 2


async def test_a_cough_keeps_the_drafts_reply(rig):
    rig.claude.mind = mind()
    async with rig.run() as j:
        await greeted(j)
        j.say("what day is it?")
        await j.until(lambda: len(j.claude.results) == 2)
        j.room.cough()
        await j.turns_reach(4)
        assert len(j.claude.asked()) == 2
        assert j.turns()[-1] == ("assistant", "Which day?")


@pytest.mark.parametrize("how", ["the-stop-key", "muting"])
@pytest.mark.parametrize("finished", [False, True], ids=["writing", "written"])
async def test_words_he_drops_leave_the_session(rig, how, finished):
    gate = asyncio.Event()
    rig.claude.mind = mind(None if finished else gate, first="Which day?" if finished else "")
    async with rig.run() as j:
        await greeted(j)
        j.say("what day is it?")
        await j.until(lambda: len(j.claude.asked()) == 2)
        await j.until(lambda: len(j.claude.results) == 1 + finished)
        await j.silence(0.3)
        if how == "muting":
            j.mute()
            await j.silence(0.2)
            j.mute(False)
        else:
            j.stop()
            await j.silence(0.2)
        j.say("make it Friday please.")
        query = await answered(j)
        holds_only_what_happened(query, 2, "what day", "Which day?")


async def test_the_stop_key_while_he_speaks_keeps_his_words(rig):
    gate = asyncio.Event()
    rig.claude.mind = mind(gate, first="")
    async with rig.run() as j:
        await greeted(j)
        j.say("Book the lab")
        await j.until(lambda: len(j.claude.asked()) == 2)
        j.say("on the second floor for Thursday please.")
        half = len(j.room.pending) // 2
        await j.until(lambda: len(j.room.pending) < half)
        j.stop()
        query = await answered(j)
        holds_only_what_happened(query, 2)
        assert "Book the lab" in query.prompt


@pytest.mark.parametrize(
    ("fault", "messages"), [("slow", 2), ("fails-once", 2), ("fails-twice", 1)]
)
async def test_a_fork_that_is_slow_or_fails_still_rewinds(rig, fault, messages):
    gate, ready = asyncio.Event(), asyncio.Event()
    forks = []

    async def before_fork():
        forks.append(True)
        if fault == "slow":
            await ready.wait()
        elif len(forks) <= (1 if fault == "fails-once" else 2):
            raise CLIConnectionError("the fork failed")

    rig.claude.mind = mind(gate)
    async with rig.run() as j:
        await greeted(j)
        rig.claude.before_fork = before_fork
        j.say("Book the lab")
        await j.until(lambda: len(j.claude.asked()) == 2)
        j.say("for Thursday please.")
        if fault == "slow":
            await j.silence(1.0)
            assert len(j.claude.asked()) == 2
            ready.set()
        query = await answered(j)
        holds_only_what_happened(query, messages, "Which day?")
        assert "Book the lab" in query.prompt
        if messages == 1:
            assert "Hi." in Path(query.client.options.system_prompt["path"]).read_text()


async def test_the_first_utterance_of_a_session_is_replaced(rig):
    gate = asyncio.Event()
    rig.claude.mind = mind(gate)
    async with rig.run() as j:
        j.say("Book the lab")
        await j.until(lambda: j.claude.asked("Book"))
        j.say("for Thursday please.")
        query = await answered(j)
        holds_only_what_happened(query, 1, "Which day?")
        assert "Book the lab" in query.prompt


async def test_a_notice_of_a_dropped_draft_is_told_once_later(rig):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)
    gate = asyncio.Event()

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif "lunch" in query.prompt:
            yield wait(gate)
        elif REPORT in query.prompt:
            yield say(NEWS)

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        await j.quiet()
        j.say(LONG)
        half = len(j.room.pending) // 2
        await j.until(lambda: len(j.room.pending) < half)
        builder.finish(REPORT)
        await j.until(lambda: j.claude.asked("lunch"))
        await j.silence(0.3)
        j.stop()
        await j.until(lambda: NEWS in j.heard)
        await j.quiet()
        await j.silence(1.0)
        assert j.heard.count(NEWS) == 1
        told = j.claude.asked(REPORT)[-1]
        assert "lunch" not in told.holds()
        assert "\n".join(told.users()).count(REPORT) == 1


async def test_an_unused_fork_leaves_no_transcript(rig, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    rig.claude.disk = True
    rig.claude.mind = mind(first="Friday.")

    def transcripts() -> list[str]:
        return [path.stem for path in (tmp_path / "claude").rglob("*.jsonl")]

    def live() -> list[str]:
        return [c.sid for c in rig.claude.clients if c.connected and c.kind == "system1"]

    async with rig.run() as j:
        await greeted(j)
        j.say("what day is it?")
        await j.until(lambda: len(j.claude.results) == 2)
        j.room.cough()
        await j.turns_reach(4)
        await j.quiet()
        for turns, line in enumerate(["hello again.", "hello once more."], 3):
            j.say(line, after=0.5)
            await j.turns_reach(2 * turns)
            await j.quiet()
        await j.until(lambda: transcripts() == live() and len(live()) == 1)
    assert len(transcripts()) <= 1


@pytest.mark.parametrize("kind", ["typed", "news"])
async def test_a_tool_running_in_a_turn_without_a_draft_finishes_and_stays(rig, kind):
    builder = ClaudeCodeSession(rig.config.sessions.registry_dir, rig.config.sessions.projects_dir)
    rig.set(automation={"terminal": True}, claude={"permissions": "auto"})
    done = asyncio.Event()

    async def window(*_):
        await done.wait()
        return "7"

    rig.mac.rule("do script", window)
    act = [use("terminal_run", folder=str(rig.config.paths.wiki_dir)), say("It is open.")]

    def answer(query):
        if "watch the builder" in query.prompt:
            yield use("watch_session", session_id="builder", until="idle")
            yield say("Watching.")
        elif "[Typed]: open" in query.prompt or (REPORT in query.prompt and kind == "news"):
            for step in act:  # noqa: UP028 - a list takes no send()
                yield step

    rig.claude.mind = answer
    async with rig.run() as j:
        j.say("watch the builder.")
        await j.until(lambda: "Watching." in j.heard)
        await j.quiet()
        if kind == "typed":
            j.type("open a terminal")
        else:
            builder.finish(REPORT)
        await j.until(lambda: rig.mac.ran("do script"))
        if kind == "typed":
            j.stop()
        j.say("never mind the window.", after=0.1)
        await j.silence(0.5)
        done.set()
        await j.until(lambda: j.claude.asked("never mind"))
        assert "window 7" in j.claude.asked("never mind")[-1].holds().lower()
