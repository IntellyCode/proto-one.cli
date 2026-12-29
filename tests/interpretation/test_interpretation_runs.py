import asyncio
import datetime
from zoneinfo import ZoneInfo

import pytest

from jarvis.config import JarvisConfig
from jarvis.config.interpretation_config import InterpretationConfig
from jarvis.interpretation import InterpretationRuns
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
    """One `InterpretationRuns` with what it published and opened.

    Its memory pass fails with the errors in `passes`.
    """

    def __init__(self, config, gateway, memory, notes, prompts, clock):
        self.published = []
        self.opened = []
        self.passes: list[Exception] = []
        self.holds: list[asyncio.Event] = []
        time = TimeSense(memory.turns, memory.conversations, ZONE, owner())
        self.interpretation_runs = InterpretationRuns(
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
        [tool] = [tool for tool in served(self.interpretation_runs.tools) if tool.name == called]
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
    task = asyncio.create_task(world.interpretation_runs.run())
    await asyncio.sleep(0)
    yield task
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def write_run(gateway, name: str = "mail", title: str = "Your mail"):
    gateway.script("interpretation", hands_on(name))
    gateway.script("interpretation", saves(title))


@pytest.mark.parametrize("at", ["22:00", 1320])
async def test_a_night_runs_when_the_set_time_of_the_configured_zone_passes(
    world, nightly, gateway, clock
):
    write_run(gateway)
    clock.move(tokyo(1, 21, 59))
    await asyncio.sleep(0)
    assert gateway.opens == []

    clock.move(tokyo(1, 22))
    await until(lambda: world.published)

    assert "Your mail" in world.published[0].text and len(gateway.opens) == 2


async def test_a_night_noticed_a_few_minutes_late_still_runs(world, nightly, gateway, clock):
    write_run(gateway)
    clock.move(tokyo(1, 22, 4))

    await until(lambda: world.published)


async def test_a_night_slept_through_is_let_go_and_the_next_one_runs(
    world, nightly, gateway, clock
):
    write_run(gateway)
    clock.move(tokyo(1, 23))
    await asyncio.sleep(0)
    assert gateway.opens == []

    clock.move(tokyo(2, 22))
    await until(lambda: world.published)

    assert len(gateway.opens) == 2


async def test_a_start_just_after_the_set_time_waits_for_the_next_day(world, gateway, clock):
    clock.now = tokyo(1, 22, 1)
    task = asyncio.create_task(world.interpretation_runs.run())
    await asyncio.sleep(0)
    write_run(gateway)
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

    write_run(gateway)
    clock.move(tokyo(2, 22))

    await until(lambda: world.published)


async def test_a_run_he_asked_for_that_raises_says_it_failed(world):
    world.passes.append(RuntimeError("the pass broke"))

    await world.call("start_interpretation_run")
    await until(lambda: world.published)

    assert "failed" in world.published[0].text


async def test_the_start_answers_at_once_and_the_end_is_one_notice_with_the_summaries(
    world, gateway
):
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("mail", "silence"))
    gateway.script("interpretation", [Pause(release), *saves("Your mail")])
    gateway.script("interpretation", [Pause(release), *saves("Your silence")])

    assert "begun" in await world.call("start_interpretation_run")
    assert world.published == []
    release.set()
    await until(lambda: world.published)
    await world.idle()

    [notice] = world.published
    assert notice.kind == "status" and notice.expires_ts is None
    lines = notice.text.splitlines()
    assert all(line.startswith("[Status]: ") for line in lines)
    assert "20:00" in lines[0] and "Alex" in lines[0]
    assert (
        "Interpretations written" in lines[1] and "2 new" in lines[1] and "0 rewritten" in lines[1]
    )
    assert "Your mail" in lines[2] and "In short." in lines[2] and "mail" in lines[2]
    assert "still" in lines[2] and "Your silence" in lines[3]


async def test_a_second_start_is_refused_until_the_run_has_ended(world, gateway, clock):
    release = asyncio.Event()
    gateway.script("interpretation", [Pause(release), *hands_on()])

    await world.call("start_interpretation_run")
    clock.now += 120
    again = await world.call("start_interpretation_run")
    assert "under way" in again and "20:00" in again
    release.set()
    await world.idle()

    gateway.script("interpretation", hands_on())
    assert "begun" in await world.call("start_interpretation_run")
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
    progress = await world.call("interpretation_progress")
    assert "night" in progress and "under way" in progress
    release.set()
    await until(lambda: world.published)

    assert "night" in world.published[0].text and "ended" in world.published[0].text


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

    assert "Interpretations written" not in world.published[0].text


async def test_a_night_without_interpretations_is_silent_and_an_asked_run_reports_it(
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

    assert "Interpretations written" not in world.published[0].text


async def test_a_run_stopped_by_usage_reports_what_it_lost(world, gateway):
    gateway.script("interpretation", hands_on("mail"))
    gateway.script("interpretation", [Fail(UsagePausedError("Opus limit"))])

    await world.call("start_interpretation_run")
    await until(lambda: world.published)

    assert "usage" in world.published[0].text
    assert "mail" in world.published[0].text


async def test_spent_usage_refuses_the_start_with_the_refusal_line(world, gateway):
    gateway.available = False

    assert "spent" in await world.call("start_interpretation_run")
    await world.idle()
    assert world.published == []


async def test_cancelling_the_nightly_task_ends_the_run_and_keeps_saved_interpretations(
    world, gateway, notes
):
    task = asyncio.create_task(world.interpretation_runs.run())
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
    assert notes.interpretations.find("mail").title == "Your mail"
    assert world.published == []


@pytest.mark.parametrize("max_running", [1])
async def test_progress_names_the_subjects_by_where_they_stand(world, gateway, clock):
    gateway.script("interpretation", [*hands_on("mail", "silence", "lunch")[:-1], Hold()])
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", [Hold()])
    before = await world.call("interpretation_progress")
    assert "not under way" in before and "started" in before

    await world.call("start_interpretation_run")
    await until(lambda: len(gateway.opens) == 3 and gateway.sessions[1].closed)

    during = await world.call("interpretation_progress")
    assert "Alex" in during and "20:00" in during and "under way" in during
    assert "looked for" in during
    assert "Written" in during and "mail" in during
    assert "Being thought through" in during and "silence" in during
    assert "Waiting" in during and "lunch" in during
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

    assert "stopped" in answer and "Written" in answer
    assert "mail" in answer and "silence" in answer and "lunch" in answer
    assert all(session.closed for session in gateway.sessions)
    assert world.published == []
    assert notes.interpretations.find("mail").title == "Your mail"
    assert await memory.kv.get("interpretation.last_run_ts") is None
    untold = await memory.kv.get("interpretation.untold")
    assert "silence" in untold and "lunch" in untold and "mail" not in untold
    progress = await world.call("interpretation_progress")
    assert "under way" in progress and "20:00" in progress


async def test_a_stop_with_nothing_under_way_says_so(world):
    assert "not under way" in await world.call("stop_interpretation_run")


async def test_the_nights_go_on_after_a_stopped_run(world, nightly, gateway, clock):
    gateway.script("interpretation", [Hold()])
    clock.move(tokyo(1, 22))
    await until(lambda: gateway.opens)
    await world.call("stop_interpretation_run")

    write_run(gateway)
    clock.move(tokyo(2, 22))

    await until(lambda: world.published)


async def test_an_interpretation_is_opened_and_closed_by_name(world, gateway, notes):
    notes.interpretations.draft("mail").save("Your mail", "In short.", True, "You want less mail.")

    await world.call("show_interpretation", name="mail")
    assert world.opened == [str(notes.interpretations.root / "open" / "mail.md")]
    assert "lunch" in await world.call("show_interpretation", name="lunch")

    await world.call("close_interpretation", name="mail", reason="Settled.")
    assert notes.interpretations.find("mail").folder == "closed"
    assert "closed" in await world.call("close_interpretation", name="mail", reason="Again.")


async def test_the_prompt_section_holds_the_interpretations_as_they_stand(world, notes):
    assert "mail" not in world.interpretation_runs.prompt_section()

    notes.interpretations.draft("mail").save("Your mail", "In short.", True, "You want less mail.")

    section = world.interpretation_runs.prompt_section()
    assert "mail" in section and "In short." in section


async def test_the_report_tells_a_rewritten_interpretation_and_leaves_a_closed_one_out(
    world, gateway, notes
):
    notes.interpretations.draft("mail").save("Your mail", "In short.", True, "You want less mail.")
    release = asyncio.Event()
    gateway.script("interpretation", hands_on("mail", "silence", "lunch"))
    gateway.script("interpretation", saves("Your mail"))
    gateway.script("interpretation", saves("Your silence"))
    gateway.script("interpretation", [*saves("Your lunch")[:-1], Pause(release), RESULT])

    await world.call("start_interpretation_run")
    await until(lambda: notes.interpretations.find("lunch") is not None)
    notes.interpretations.close("silence", "No matter.")
    release.set()
    await until(lambda: world.published)

    [notice] = world.published
    count = next(line for line in notice.text.splitlines() if "Interpretations written" in line)
    assert "2" in count and "1 new" in count and "1 rewritten" in count
    assert any("Your mail" in line and "Rewritten" in line for line in notice.text.splitlines())
    assert any("Your lunch" in line and "New" in line for line in notice.text.splitlines())
    assert "silence" not in notice.text
