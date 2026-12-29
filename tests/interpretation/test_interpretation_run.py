import asyncio
import os
from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.interpretation.interpretation_run import LAST_RUN, InterpretationRun
from jarvis.memory import MemoryStore
from jarvis.personality.time_sense import TimeSense
from jarvis.reflector.reflector import Reflector
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.skills.skills import BUNDLED_PLUGIN
from jarvis.tools import Act
from tests.brain.conftest import intentions_of
from tests.fakes.fake_gateway import UseTool
from tests.fakes.fake_sdk_session import Fail, Hold, Pause
from tests.fakes.owner import owner
from tests.interpretation.samples import (
    NOW,
    RESULT,
    Clock,
    answers,
    hands_on,
    saves,
    say,
    until,
)
from tests.memory.samples import turn

FINDER = "interpretation-find"


@pytest.fixture
def run(
    settings: JarvisConfig,
    gateway,
    memory: MemoryStore,
    notes,
    prompts,
    character,
    clock: Clock,
    tmp_path: Path,
) -> InterpretationRun:
    time = TimeSense(memory.turns, memory.conversations, settings.time.timezone, owner())
    reflector = Reflector(
        gateway,
        prompts,
        memory.turns,
        memory.exchanges,
        memory.kv,
        notes,
        intentions_of(memory),
        settings.memory_file,
        owner(),
        "Jarvis",
        character,
        BUNDLED_PLUGIN,
        tmp_path / "preferences.md",
        time,
    )
    return InterpretationRun(
        settings, gateway, memory, notes, reflector.start, prompts, owner(), time, clock
    )


def opened(gateway) -> list[str]:
    return [options["job_id"] for options in gateway.opens]


async def test_each_subject_handed_on_becomes_an_essay(run, gateway, notes, memory):
    await say(memory, "T-1", NOW - 100, "Read me only the important mail.")
    gateway.script("interpretation", hands_on("mail", "silence"))
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", saves("Your silence"))

    outcome = await run.run(asked=True)

    assert outcome.written == ["mail", "silence"] and outcome.failed == []
    assert [subject.name for subject in outcome.subjects] == ["mail", "silence"]
    assert notes.essays.find("mail").title == "Your mail"
    assert notes.essays.find("silence").folder == "open"
    assert "# Where to look\nMonday." in gateway.sessions[1].prompts[0]
    assert all(session.closed for session in gateway.sessions)


@pytest.mark.parametrize("max_running", [2])
async def test_no_more_than_max_running_interpreters_at_once(run, gateway):
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("a", "b", "c"))
    for name in ("a", "b", "c"):
        gateway.script("interpretation", [Pause(release), *saves(name)])

    task = asyncio.create_task(run.run(asked=True))
    await until(lambda: len(gateway.opens) == 3 and gateway.sessions[0].closed)
    for _ in range(20):
        await asyncio.sleep(0)
    assert len(gateway.opens) == 3
    release.set()
    outcome = await task

    assert sorted(outcome.written) == ["a", "b", "c"]


async def test_a_name_handed_on_twice_is_answered_and_runs_once(run, gateway):
    gateway.script("interpretation", hands_on("mail", "mail"))
    gateway.script("interpretation", saves("Your mail"))

    outcome = await run.run(asked=True)

    assert answers(gateway, FINDER) == ["Handed on mail.", "mail is already handed on."]
    assert opened(gateway) == [FINDER, "interpretation-mail"]
    assert outcome.written == ["mail"]


async def test_a_failed_or_unsaved_subject_leaves_the_others_standing(run, gateway, notes):
    gateway.script("interpretation", hands_on("broken", "mute", "capped", "fine"))
    gateway.script("interpretation", [Fail(TimeoutError("no answer"))])
    gateway.script("interpretation", [RESULT])
    gateway.script("interpretation", [RESULT.model_copy(update={"is_error": True})])
    gateway.script("interpretation", saves("Fine"))

    outcome = await run.run(asked=True)

    assert outcome.written == ["fine"]
    assert outcome.failed == ["broken", "mute", "capped"]
    assert not outcome.usage_stopped
    assert notes.essays.find("mute") is None


@pytest.mark.parametrize("max_running", [1])
async def test_spent_usage_stops_the_handing_out(run, gateway, memory):
    gateway.script("interpretation", hands_on("first", "second"))
    gateway.script("interpretation", [Fail(UsagePausedError("Opus limit"))])

    outcome = await run.run(asked=True)

    assert outcome.usage_stopped and outcome.failed == ["first", "second"]
    assert opened(gateway) == [FINDER, "interpretation-first"]
    assert gateway.available
    assert await memory.kv.get("interpretation.last_run_ts") is None


async def test_spent_usage_opens_no_session(run, gateway):
    gateway.available = False

    outcome = await run.run(asked=True)

    assert outcome.usage_stopped and gateway.opens == []


async def test_a_night_with_nothing_new_opens_no_session(run, gateway, memory, clock):
    await say(memory, "T-1", NOW - 100, "Think about us.")
    gateway.script("interpretation", hands_on())
    await run.run(asked=False)
    clock.now += 86_400

    outcome = await run.run(asked=False)

    assert outcome.skipped and len(gateway.opens) == 1
    gateway.script("interpretation", hands_on())
    assert not (await run.run(asked=True)).skipped
    await say(memory, "T-2", clock.now + 5, "The mail again.")
    clock.now += 86_400
    gateway.script("interpretation", hands_on())
    assert not (await run.run(asked=False)).skipped
    assert len(gateway.opens) == 3


async def test_a_finder_that_hands_on_nothing_ends_the_run(run, gateway, memory):
    gateway.script("interpretation", hands_on())

    outcome = await run.run(asked=True)

    assert outcome.subjects == [] and not outcome.search_failed
    assert await memory.kv.get("interpretation.last_run_ts") == repr(NOW)
    assert "This is the first run." in gateway.sessions[0].prompts[0]


async def test_a_failing_finder_keeps_what_it_handed_on(run, gateway, memory):
    gateway.script("interpretation", [*hands_on("mail")[:-1], Fail(RuntimeError("lost"))])
    gateway.script("interpretation", saves("Your mail"))

    outcome = await run.run(asked=True)

    assert outcome.search_failed and outcome.written == ["mail"]
    assert await memory.kv.get("interpretation.last_run_ts") is None


@pytest.mark.parametrize("memory_pass", [True])
async def test_cancelling_closes_the_sessions_and_leaves_the_memory_pass_running(
    run, gateway, memory
):
    await say(memory, "T-1", NOW - 100, "Remember my mail.")
    release = asyncio.Event()
    gateway.script("memory", [Pause(release), RESULT])

    task = asyncio.create_task(run.run(asked=True))
    await until(lambda: len(gateway.opens) == 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert not gateway.sessions[0].closed
    release.set()
    await until(lambda: gateway.sessions[0].closed)


async def test_cancelling_closes_the_finder_and_the_interpreters(run, gateway):
    gateway.script("interpretation", [*hands_on("mail")[:-1], Hold()])
    gateway.script("interpretation", [Hold()])

    task = asyncio.create_task(run.run(asked=True))
    await until(lambda: len(gateway.opens) == 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert [session.closed for session in gateway.sessions] == [True, True]


async def test_an_earlier_essay_reaches_its_interpreter_with_his_words(run, gateway, notes):
    notes.essays.draft("mail").save("Your mail", "In short.", True, "You want less mail.")
    path = notes.essays.root / "open" / "mail.md"
    path.write_text(path.read_text() + "\nNo, only mail from people.\n")
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", saves("Your mail, again", "Mail from people."))

    await run.run(asked=True)

    message = gateway.sessions[1].prompts[0]
    assert "You want less mail.\n\nNo, only mail from people." in message
    assert "[+ No, only mail from people. +]" in message
    assert "### mail (written" in gateway.sessions[0].prompts[0]
    assert notes.essays.find("mail").title == "Your mail, again"


async def test_an_interpreter_edits_its_essay_and_learns_why_a_write_is_refused(
    run, gateway, notes
):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script(
        "interpretation",
        [
            UseTool("edit_essay", old_text="asked", new_text="wished"),
            *saves("Your mail")[:-1],
            UseTool("edit_essay", old_text="asked", new_text="wished"),
            RESULT,
        ],
    )

    await run.run(asked=True)

    refused, saved, edited = gateway.answers[1:]
    assert refused[2]["is_error"] and not edited[2].get("is_error")
    assert "You wished for it." in notes.essays.find("mail").text


async def test_the_reading_tools_read_the_record(run, gateway, memory):
    await say(memory, "T-1", NOW - 100, "Read me only the important mail.")
    gateway.script(
        "interpretation",
        [
            UseTool("search_conversations", words="important"),
            UseTool("read_conversation", start="2026-01-01"),
            RESULT,
        ],
    )

    await run.run(asked=True)

    found, read = answers(gateway, FINDER)
    assert "important mail" in found and "important mail" in read


async def test_no_session_holds_a_tool_that_writes_a_file(run, gateway, settings):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", saves("Your mail"))

    await run.run(asked=True)

    reading = ["read_conversation", "search_conversations", "recall_thread"]
    finder, interpreter = (options["toolset"] for options in gateway.opens)
    assert finder.names() == [*reading, "interpret_subject"]
    assert interpreter.names() == [*reading, "save_essay", "edit_essay"]
    assert finder.names(Act.LOOK) == finder.names()
    assert interpreter.names(Act.LOOK) == interpreter.names()
    data = settings.paths.data_dir
    for options in gateway.opens:
        access = options["access"]
        assert access.write == []
        assert access.read_reason(str(data / "logs" / "jarvis.log")) is None
        assert access.read_reason(str(data / "logs" / "debug.log")) is not None
        assert access.read_reason(str(data / "memory" / "MEMORY.md")) is not None


async def test_read_conversation_with_only_his_words_leaves_the_replies_out(run, gateway, memory):
    await say(memory, "T-1", NOW - 100, "Read me only the important mail.")
    await memory.turns.append(turn("R-1", "C-T-1", NOW - 90, "Here it is.", speaker="assistant"))
    gateway.script(
        "interpretation",
        [
            UseTool("read_conversation", start="2026-01-01", only_his_words=True),
            RESULT,
        ],
    )

    await run.run(asked=True)

    (read,) = answers(gateway, FINDER)
    assert "important mail" in read and "Here it is." not in read


async def test_the_finder_message_tells_his_words_since_the_last_run(run, gateway, memory, clock):
    await say(memory, "T-1", NOW - 100, "An old word.")
    await memory.kv.set(LAST_RUN, repr(NOW - 50))
    await say(memory, "T-2", NOW - 10, "A new word.")
    gateway.script("interpretation", [RESULT])

    await run.run(asked=True)

    message = gateway.sessions[0].prompts[0]
    assert (
        "# His words\nSince the last run, he has said 1 turns, which fill about 1 pages" in message
    )
    assert "read_conversation with only_his_words" in message


async def test_the_finder_message_says_when_he_has_said_nothing(run, gateway, memory):
    gateway.script("interpretation", [RESULT])

    await run.run(asked=True)

    assert "# His words\nIn all, he has said nothing on record." in gateway.sessions[0].prompts[0]


async def test_the_finder_runs_at_high_effort_and_each_interpreter_at_medium(run, gateway):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", saves("Your mail"))

    await run.run(asked=True)

    finder, interpreter = (options["effort"] for options in gateway.opens)
    assert (finder, interpreter) == ("high", "medium")


def comment(notes, name: str, ts: float):
    """Writes a line of the owner's into the open essay `name`, saved at `ts`."""
    path = notes.essays.root / "open" / f"{name}.md"
    path.write_text(path.read_text() + "\nNo, only mail from people.\n")
    os.utime(path, (ts, ts))


async def test_a_night_whose_only_news_is_his_comment_runs_and_shows_it(
    run, gateway, notes, memory, clock
):
    await say(memory, "T-1", NOW - 100, "Think about us.")
    gateway.script("interpretation", hands_on())
    await run.run(asked=False)
    for name in ("mail", "lunch"):
        notes.essays.draft(name).save(name, "In short.", True, "You want less.")
    comment(notes, "mail", NOW + 100)
    clock.now += 86_400
    gateway.script("interpretation", hands_on())

    outcome = await run.run(asked=False)

    assert not outcome.skipped
    heads = [
        line for line in gateway.sessions[1].prompts[0].splitlines() if line.startswith("### ")
    ]
    assert heads[0].startswith("### lunch") and "by hand" not in heads[0]
    assert heads[1].startswith("### mail") and "written into by hand since" in heads[1]
    clock.now += 86_400
    assert (await run.run(asked=False)).skipped


async def test_an_essay_he_closes_while_it_is_rewritten_stays_closed(run, gateway, notes):
    notes.essays.draft("mail").save("Your mail", "In short.", True, "You want less mail.")
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", [Pause(release), *saves("Your mail, again")])

    task = asyncio.create_task(run.run(asked=True))
    await until(lambda: len(gateway.opens) == 2)
    notes.essays.close("mail", "It does not matter.")
    release.set()
    outcome = await task

    assert outcome.written == [] and outcome.failed == []
    assert notes.essays.find("mail").folder == "closed"
    [answer] = answers(gateway, "interpretation-mail")
    assert "It does not matter." in answer and "End here" in answer


async def test_a_run_whose_interpreters_all_fail_is_unfinished_and_tells_the_next_finder(
    run, gateway, memory
):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", [Fail(RuntimeError("lost"))])

    await run.run(asked=True)

    assert await memory.kv.get(LAST_RUN) is None
    gateway.script("interpretation", [Fail(RuntimeError("lost again"))])
    await run.run(asked=True)
    gateway.script("interpretation", hands_on())
    await run.run(asked=True)
    message = gateway.sessions[3].prompts[0]
    assert "# Still untold" in message and "- mail: The mail." in message
    gateway.script("interpretation", hands_on())
    await run.run(asked=True)
    assert "# Still untold" not in gateway.sessions[4].prompts[0]


async def test_a_run_with_some_failed_interpreters_names_them_to_the_next_finder(
    run, gateway, memory
):
    gateway.script("interpretation", hands_on("mail", "silence"))
    gateway.script("interpretation", [Fail(RuntimeError("lost"))])
    gateway.script("interpretation", saves("Your silence"))

    await run.run(asked=True)

    assert await memory.kv.get(LAST_RUN) == repr(NOW)
    gateway.script("interpretation", hands_on())
    await run.run(asked=True)
    message = gateway.sessions[3].prompts[0]
    assert "- mail: The mail." in message and "- silence:" not in message


async def test_a_session_is_told_each_open_log_by_its_path_and_no_debug_log(run, gateway, config):
    logs = config.paths.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "jarvis.log").write_text("open")
    (logs / "debug.log").write_text("private")
    gateway.script("interpretation", [RESULT])

    await run.run(asked=True)

    message = gateway.sessions[0].prompts[0]
    assert f"- log: {logs / 'jarvis.log'}" in message
    assert "debug.log" not in message
