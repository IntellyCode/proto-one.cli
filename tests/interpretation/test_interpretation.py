import asyncio
import datetime
from zoneinfo import ZoneInfo

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.interpretation_config import InterpretationConfig
from jarvis.interpretation import Interpretation
from jarvis.memory import MemoryStore
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk.usage_paused_error import UsagePausedError
from tests.fakes.fake_sdk_session import Fail, Hold, Pause
from tests.fakes.owner import owner
from tests.fakes.served import served
from tests.interpretation.samples import RESULT, Clock, hands_on, saves, until

ZONE = "Asia/Tokyo"
"""A zone apart from the machine's."""


def tokyo(day: int, hour: int, minute: int = 0) -> float:
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=ZoneInfo(ZONE)).timestamp()


@pytest.fixture
def clock() -> Clock:
    return Clock(tokyo(1, 20))


@pytest.fixture
def at() -> object:
    """The setting as YAML hands it over; a test overrides it."""
    return "22:00"


@pytest.fixture
def zoned(settings: JarvisConfig, at: object) -> JarvisConfig:
    values = settings.experimental.interpretation.model_dump() | {"at": at}
    section = InterpretationConfig.model_validate(values)
    return settings.model_copy(
        update={
            "experimental": settings.experimental.model_copy(update={"interpretation": section}),
            "time": settings.time.model_copy(update={"timezone": ZONE}),
        }
    )


class World:
    """One `Interpretation` with what it published and opened, and the faults of its memory pass."""

    def __init__(self, config, gateway, memory, notes, prompts, clock):
        self.published = []
        self.opened = []
        self.passes: list[Exception] = []
        self.holds: list[asyncio.Event] = []
        time = TimeSense(memory.turns, memory.conversations, ZONE, owner())
        self.interpretation = Interpretation(
            config,
            gateway,
            memory,
            notes,
            prompts,
            owner(),
            time,
            self._learn,
            self.published.append,
            self._open,
            clock,
            clock.sleep,
        )

    def _learn(self):
        if self.passes:
            raise self.passes.pop()
        if self.holds:
            return asyncio.create_task(self.holds.pop().wait())
        return None

    async def _open(self, path: str):
        self.opened.append(path)

    async def call(self, called: str, /, **args) -> str:
        """Calls one of System 1's tools and returns the text of its answer."""
        [tool] = [tool for tool in served(self.interpretation.tools) if tool.name == called]
        return (await tool.handler(args))["content"][0]["text"]

    async def idle(self):
        """Waits until no run is under way."""
        await until(
            lambda: all(task.get_name() != "interpretation_run" for task in asyncio.all_tasks())
        )


@pytest.fixture
def world(zoned, gateway, memory: MemoryStore, notes, prompts, clock) -> World:
    return World(zoned, gateway, memory, notes, prompts, clock)


@pytest.fixture
async def nightly(world: World):
    """The nightly task, running as the app runs it."""
    task = asyncio.create_task(world.interpretation.run())
    await asyncio.sleep(0)
    yield task
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def essay_run(gateway, name: str = "mail", title: str = "Your mail"):
    gateway.script("interpretation", hands_on(name))
    gateway.script("interpretation", saves(title))


@pytest.mark.parametrize("at", ["22:00", 1320])
async def test_a_night_runs_when_the_set_time_of_the_configured_zone_passes(
    world, nightly, gateway, clock
):
    essay_run(gateway)
    clock.move(tokyo(1, 21, 59))
    await asyncio.sleep(0)
    assert gateway.opens == []

    clock.move(tokyo(1, 22))
    await until(lambda: world.published)

    assert "Your mail" in world.published[0].text and len(gateway.opens) == 2


async def test_a_night_noticed_a_few_minutes_late_still_runs(world, nightly, gateway, clock):
    essay_run(gateway)
    clock.move(tokyo(1, 22, 4))

    await until(lambda: world.published)


async def test_a_night_slept_through_is_let_go_and_the_next_one_runs(
    world, nightly, gateway, clock
):
    essay_run(gateway)
    clock.move(tokyo(1, 23))
    await asyncio.sleep(0)
    assert gateway.opens == []

    clock.move(tokyo(2, 22))
    await until(lambda: world.published)

    assert len(gateway.opens) == 2


async def test_a_start_just_after_the_set_time_waits_for_the_next_day(world, gateway, clock):
    clock.now = tokyo(1, 22, 1)
    task = asyncio.create_task(world.interpretation.run())
    await asyncio.sleep(0)
    essay_run(gateway)
    clock.move(tokyo(1, 22, 2))
    await asyncio.sleep(0)
    assert gateway.opens == []

    clock.move(tokyo(2, 22))
    await until(lambda: world.published)

    assert len(gateway.opens) == 2
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_the_nights_go_on_after_a_run_that_raises(world, nightly, gateway, clock):
    world.passes.append(RuntimeError("the pass broke"))
    clock.move(tokyo(1, 22))
    await until(lambda: not world.passes)
    await world.idle()
    assert world.published == [] and not nightly.done()

    essay_run(gateway)
    clock.move(tokyo(2, 22))

    await until(lambda: world.published)


async def test_a_run_he_asked_for_that_raises_says_it_failed(world):
    world.passes.append(RuntimeError("the pass broke"))

    await world.call("start_interpretation_run")
    await until(lambda: world.published)

    assert "It failed before it finished." in world.published[0].text


async def test_the_start_answers_at_once_and_the_end_is_one_notice_with_the_summaries(
    world, gateway
):
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("mail", "silence"))
    gateway.script("interpretation", [Pause(release), *saves("Your mail")])
    gateway.script("interpretation", [Pause(release), *saves("Your silence")])

    assert "has begun" in await world.call("start_interpretation_run")
    assert world.published == []
    release.set()
    await until(lambda: world.published)
    await world.idle()

    [notice] = world.published
    assert notice.kind == "status" and notice.expires_ts is None
    lines = notice.text.splitlines()
    assert all(line.startswith("[Status]: ") for line in lines)
    assert "asked for ended" in lines[0] and lines[0].endswith("20:00.")
    assert lines[1] == "[Status]: Essays written: 2, of them 2 new and 0 rewritten."
    assert "Your mail" in lines[2] and "In short." in lines[2] and "name mail" in lines[2]
    assert "to say" in lines[2] and "Your silence" in lines[3]


async def test_a_second_start_is_refused_until_the_run_has_ended(world, gateway, clock):
    release = asyncio.Event()
    gateway.script("interpretation", [Pause(release), *hands_on()])

    await world.call("start_interpretation_run")
    clock.now += 120
    again = await world.call("start_interpretation_run")
    assert "already under way" in again and "20:00" in again
    release.set()
    await world.idle()

    gateway.script("interpretation", hands_on())
    assert "has begun" in await world.call("start_interpretation_run")
    await until(lambda: len(world.published) == 2)
    assert len(gateway.opens) == 2


async def test_a_night_run_he_asks_about_reports_to_him(world, nightly, gateway, clock):
    release = asyncio.Event()
    gateway.script("interpretation", [Pause(release), *hands_on()])
    clock.move(tokyo(1, 22))
    await until(lambda: gateway.opens)

    assert "already under way" in await world.call("start_interpretation_run")
    release.set()

    await until(lambda: world.published)


async def test_a_night_run_he_asks_about_stays_the_nights_in_progress_and_report(
    world, nightly, gateway, clock
):
    release = asyncio.Event()
    gateway.script("interpretation", [Pause(release), *hands_on()])
    clock.move(tokyo(1, 22))
    await until(lambda: gateway.opens)

    await world.call("start_interpretation_run")
    assert "thinking of the night is under way" in await world.call("interpretation_progress")
    release.set()
    await until(lambda: world.published)

    assert "thinking of the night ended" in world.published[0].text


async def test_a_night_run_he_asks_about_during_its_memory_pass_is_not_skipped(
    world, nightly, gateway, memory, clock
):
    await memory.kv.set("interpretation.last_run_ts", repr(tokyo(1, 21)))
    release = asyncio.Event()
    world.holds.append(release)
    gateway.script("interpretation", hands_on())
    clock.move(tokyo(1, 22))
    await until(lambda: not world.holds)

    await world.call("start_interpretation_run")
    release.set()
    await until(lambda: world.published)

    assert "found nothing" in world.published[0].text


async def test_a_night_without_essays_is_silent_and_an_asked_run_reports_it(
    world, nightly, gateway, clock
):
    gateway.script("interpretation", hands_on())
    clock.move(tokyo(1, 22))
    await until(lambda: gateway.opens)
    await world.idle()
    assert world.published == []

    gateway.script("interpretation", hands_on())
    await world.call("start_interpretation_run")
    await until(lambda: world.published)

    assert "found nothing" in world.published[0].text


async def test_a_run_stopped_by_usage_reports_what_it_lost(world, gateway):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", [Fail(UsagePausedError("Opus limit"))])

    await world.call("start_interpretation_run")
    await until(lambda: world.published)

    assert "usage ran out" in world.published[0].text
    assert "no essay: mail" in world.published[0].text


async def test_spent_usage_refuses_the_start_with_the_refusal_line(world, gateway):
    gateway.available = False

    assert await world.call("start_interpretation_run") == "Claude usage is spent."
    await world.idle()
    assert world.published == []


async def test_cancelling_the_nightly_task_ends_the_run_and_keeps_saved_essays(
    world, gateway, notes
):
    task = asyncio.create_task(world.interpretation.run())
    gateway.script("interpretation", [*hands_on("mail", "silence")[:-1], Hold()])
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", [Hold()])
    await world.call("start_interpretation_run")
    await until(lambda: len(gateway.opens) == 3 and gateway.sessions[1].closed)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await world.idle()

    assert all(session.closed for session in gateway.sessions)
    assert notes.essays.find("mail").title == "Your mail"
    assert world.published == []


@pytest.mark.parametrize("max_running", [1])
async def test_progress_names_the_subjects_by_where_they_stand(world, gateway, clock):
    gateway.script("interpretation", [*hands_on("mail", "silence", "lunch")[:-1], Hold()])
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", [Hold()])
    assert await world.call("interpretation_progress") == (
        "Your thinking is not under way. None has ended since you were started."
    )

    await world.call("start_interpretation_run")
    await until(lambda: len(gateway.opens) == 3 and gateway.sessions[1].closed)

    assert await world.call("interpretation_progress") == (
        "The thinking that Alex asked for is under way since Tuesday 20:00. Subjects are still "
        "being looked for. Written: mail. Being thought through: silence. Waiting: lunch."
    )
    await world.call("stop_interpretation_run")


@pytest.mark.parametrize("max_running", [2])
async def test_a_stop_keeps_what_is_written_and_tells_what_is_left(
    world, gateway, notes, memory, clock
):
    gateway.script("interpretation", [*hands_on("mail", "silence", "lunch")[:-1], Hold()])
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", [Hold()])
    gateway.script("interpretation", [Hold()])
    await world.call("start_interpretation_run")
    await until(lambda: len(gateway.opens) == 4 and gateway.sessions[1].closed)

    answer = await world.call("stop_interpretation_run")

    assert answer == (
        "Your thinking is stopped. Written: mail. Left without an essay, kept for the next run: "
        "silence, lunch. Subjects were still being looked for."
    )
    assert all(session.closed for session in gateway.sessions)
    assert world.published == []
    assert notes.essays.find("mail").title == "Your mail"
    assert await memory.kv.get("interpretation.last_run_ts") is None
    untold = await memory.kv.get("interpretation.untold")
    assert "silence" in untold and "lunch" in untold and "mail" not in untold
    assert await world.call("interpretation_progress") == (
        "Your thinking is not under way. The last run ended Tuesday 20:00."
    )


async def test_a_stop_with_nothing_under_way_says_so(world):
    assert "not under way" in await world.call("stop_interpretation_run")


async def test_the_nights_go_on_after_a_stopped_run(world, nightly, gateway, clock):
    gateway.script("interpretation", [Hold()])
    clock.move(tokyo(1, 22))
    await until(lambda: gateway.opens)
    await world.call("stop_interpretation_run")

    essay_run(gateway)
    clock.move(tokyo(2, 22))

    await until(lambda: world.published)


async def test_an_essay_is_opened_and_closed_by_name(world, gateway, notes):
    notes.essays.draft("mail").save("Your mail", "In short.", True, "You want less mail.")

    await world.call("show_essay", name="mail")
    assert world.opened == [str(notes.essays.root / "open" / "mail.md")]
    assert "no essay named lunch" in await world.call("show_essay", name="lunch")

    await world.call("close_essay", name="mail", reason="Settled.")
    assert notes.essays.find("mail").folder == "closed"
    assert "already closed" in await world.call("close_essay", name="mail", reason="Again.")


async def test_the_prompt_section_holds_the_essays_as_they_stand(world, notes):
    assert "You have written none yet." in world.interpretation.prompt_section()

    notes.essays.draft("mail").save("Your mail", "In short.", True, "You want less mail.")

    section = world.interpretation.prompt_section()
    assert section.startswith("# What you think through on your own")
    assert "### mail (written" in section and "In short." in section


async def test_the_report_tells_a_rewritten_essay_and_leaves_a_closed_one_out(
    world, gateway, notes
):
    notes.essays.draft("mail").save("Your mail", "In short.", True, "You want less mail.")
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("mail", "silence", "lunch"))
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", saves("Your silence"))
    gateway.script("interpretation", [*saves("Your lunch")[:-1], Pause(release), RESULT])

    await world.call("start_interpretation_run")
    await until(lambda: notes.essays.find("lunch") is not None)
    notes.essays.close("silence", "No matter.")
    release.set()
    await until(lambda: world.published)

    [notice] = world.published
    assert "Essays written: 2, of them 1 new and 1 rewritten." in notice.text
    assert "Rewritten essay 'Your mail'" in notice.text
    assert "New essay 'Your lunch'" in notice.text
    assert "silence" not in notice.text
