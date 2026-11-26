import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from textual.pilot import Pilot

from jarvis.bus import EventBus
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentEntry,
    AgentFinished,
    AgentOutput,
    AgentQuestion,
    AgentRecord,
    TurnView,
    UserTextSubmitted,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import TS
from tests.ui.test_jarvis_tui import CONFIG, SIZE, relayout, settle


def record(name: str, status: str = "running", **fields) -> AgentRecord:
    return AgentRecord(
        agent_id=name.ljust(32, "0"),
        name=name,
        task=f"task of {name} " * 3,
        model="sonnet",
        effort="medium",
        status=status,
        started_ts=time.time() - 65,
        **fields,
    )


class FakeAgents:
    """The owner-facing `Agents` API over a list of records, logging every action."""

    def __init__(self, records: list[AgentRecord]) -> None:
        self.records = records
        self.entry_list: list[AgentEntry] = []
        self.calls: list[tuple] = []

    def snapshot(self) -> list[AgentRecord]:
        """Returns the records."""
        return list(self.records)

    def record(self, agent_id: str) -> AgentRecord:
        """Returns one record."""
        return next(r for r in self.records if r.agent_id == agent_id)

    async def entries(self, agent_id: str) -> list[AgentEntry]:
        """Returns the entries."""
        return list(self.entry_list)

    async def message(self, agent_id: str, text: str, sender: str = "owner") -> None:
        """Logs a message."""
        self.calls.append(("message", agent_id, text, sender))

    async def interrupt(self, agent_id: str) -> None:
        """Logs an interrupt."""
        self.calls.append(("interrupt", agent_id))

    async def stop(self, agent_id: str) -> None:
        """Logs a stop."""
        self.calls.append(("stop", agent_id))

    async def resume(self, agent_id: str, text: str, sender: str = "owner") -> None:
        """Logs a resume."""
        self.calls.append(("resume", agent_id, text, sender))

    async def delete(self, agent_id: str) -> None:
        """Logs a delete and drops the record."""
        self.calls.append(("delete", agent_id))
        self.records[:] = [r for r in self.records if r.agent_id != agent_id]


def entry(kind: str, **fields) -> AgentEntry:
    return AgentEntry(ts=0.0, kind=kind, **fields)


@asynccontextmanager
async def running(
    agents: FakeAgents | None,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, list]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted)
    sources = UiSources(
        turn=lambda: TurnView(state="idle"),
        clause=lambda: None,
        connection_trouble=lambda: False,
        playing=lambda: False,
        systems=lambda: {},
        agents=agents,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor")
    async with app.run_test(size=SIZE) as pilot:
        app._poll()
        app.show_view("transcript")
        await relayout(pilot)
        yield bus, app, pilot, published


def strip_text(app: JarvisTui) -> list[str]:
    return str(app.strip.render()).split("\n")


async def test_the_strip_takes_no_rows_without_agents():
    async with running(None) as (_, app, _, _):
        assert app.strip.rows == 0 and not app.strip.display
    async with running(FakeAgents([])) as (_, app, _, _):
        assert app.strip.rows == 0 and not app.strip.display


async def test_the_strip_has_one_row_per_agent_with_name_task_and_time():
    agents = FakeAgents([record("alpha"), record("beta", "idle")])
    async with running(agents) as (_, app, pilot, _):
        await relayout(pilot)
        assert app.strip.rows == 2 and app.strip.display
        rows = strip_text(app)
        assert rows[0].startswith("● alpha") and "task of alpha" in rows[0]
        assert rows[0].endswith("1m05s") and rows[1].startswith("● beta")


async def test_the_strip_scrolls_at_six_agents():
    agents = FakeAgents([record(f"agent{i}") for i in range(6)])
    async with running(agents) as (_, app, pilot, _):
        await relayout(pilot)
        assert app.strip.rows == 5
        assert strip_text(app)[0].startswith("● agent0")
        app.strip.focus()
        await pilot.press("up")
        await settle(pilot)
        rows = strip_text(app)
        assert len(rows) == 5 and rows[-1].startswith("● agent5")
        assert rows[0].startswith("● agent1")


async def test_working_counts_the_running_agents():
    state = BrainState()
    reducer = BrainReducer(show_partials=True)
    reducer.apply(state, AgentChanged(ts=TS, agent_id="a", status="running", running_count=2), 1.0)
    assert state.agents == 2
    agents = FakeAgents([record("alpha")])
    async with running(agents) as (bus, app, pilot, _):
        bus.publish(AgentChanged(ts=TS, agent_id="a", status="running", running_count=1))
        await settle(pilot)
        assert app.bar.word.endswith("working")
        bus.publish(AgentChanged(ts=TS, agent_id="a", status="running", running_count=2))
        await settle(pilot)
        assert app.bar.word.endswith("working 2")
        bus.publish(AgentChanged(ts=TS, agent_id="a", status="idle", running_count=0))
        await settle(pilot)
        assert "working" not in app.bar.word


async def test_the_transcript_names_agent_start_finish_question_and_messages():
    agents = FakeAgents([record("alpha")])
    alpha = agents.records[0]
    async with running(agents) as (bus, app, pilot, _):
        bus.publish(
            AgentChanged(ts=TS, agent_id=alpha.agent_id, status="starting", running_count=1)
        )
        bus.publish(AgentFinished(ts=TS, agent_id=alpha.agent_id, name="alpha", report="done"))
        question = AgentQuestion(
            question_id="q1", ts=0.0, question="which?", blocking=False, default="a"
        )
        bus.publish(AgentAsked(ts=TS, agent_id=alpha.agent_id, name="alpha", question=question))
        bus.publish(
            AgentOutput(
                ts=TS, agent_id=alpha.agent_id, entry=entry("message", text="hi", sender="owner")
            )
        )
        bus.publish(
            AgentOutput(
                ts=TS, agent_id=alpha.agent_id, entry=entry("message", text="yo", sender="jarvis")
            )
        )
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "Agent alpha starts: task of alpha" in printed
        assert "Agent alpha finished" in printed
        assert "Agent alpha asks: which?" in printed
        assert "You → alpha: hi" in printed and "Jarvis → alpha: yo" in printed


async def test_a_relaunched_agent_reads_resumes_and_a_first_start_reads_starts():
    agents = FakeAgents([record("alpha", session_id="s-1"), record("beta")])
    async with running(agents) as (bus, app, pilot, _):
        for agent in agents.records:
            bus.publish(
                AgentChanged(ts=TS, agent_id=agent.agent_id, status="starting", running_count=1)
            )
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "Agent alpha resumes: task of alpha" in printed
        assert "Agent beta starts: task of beta" in printed


async def open_alpha(app: JarvisTui, pilot: Pilot) -> None:
    app.strip.focus()
    await pilot.press("enter")
    await settle(pilot)
    await settle(pilot)


async def test_the_view_shows_labels_and_tools():
    agents = FakeAgents([record("alpha")])
    agents.entry_list = [
        entry("message", text="go", sender="owner"),
        entry("text", text="working on it"),
        entry("message", text="note", sender="jarvis"),
        entry("tool_call", tool="Bash", arguments={"command": "ls"}, call_id="c1"),
        entry("tool_result", tool="Bash", text="file.txt", call_id="c1"),
    ]
    async with running(agents) as (bus, app, pilot, _):
        await open_alpha(app, pilot)
        assert app.agent_view.display and not app.transcript.display
        printed = "\n".join(app.agent_view.printed)
        assert "You: go" in printed and "alpha: working on it" in printed
        assert "Jarvis: note" in printed and "▸ Bash(" in printed
        bus.publish(
            AgentOutput(
                ts=TS, agent_id=agents.records[0].agent_id, entry=entry("text", text="later")
            )
        )
        await settle(pilot)
        await settle(pilot)
        await settle(pilot)
        assert "alpha: later" in "\n".join(app.agent_view.printed)
        await pilot.press("escape")
        await settle(pilot)
        assert app.transcript.display and not app.agent_view.display


async def test_input_in_the_view_goes_to_the_agent_and_keys_act_on_it():
    agents = FakeAgents([record("alpha")])
    alpha = agents.records[0].agent_id
    async with running(agents) as (_, app, pilot, published):
        await open_alpha(app, pilot)
        await pilot.press(*"also check Y", "enter")
        await pilot.press("ctrl+x")
        await pilot.press("ctrl+k")
        await pilot.press(*"go on", "ctrl+e")
        await settle(pilot)
        assert agents.calls == [
            ("message", alpha, "also check Y", "owner"),
            ("interrupt", alpha),
            ("stop", alpha),
            ("resume", alpha, "go on", "owner"),
        ]


async def test_delete_asks_once_then_removes_the_row():
    agents = FakeAgents([record("alpha"), record("beta")])
    async with running(agents) as (_, app, pilot, _):
        app.strip.focus()
        await pilot.press("delete")
        await settle(pilot)
        assert "press Delete again" in strip_text(app)[0]
        await pilot.press("down")
        await settle(pilot)
        assert "press Delete again" not in strip_text(app)[0]
        await pilot.press("delete", "delete")
        await settle(pilot)
        await settle(pilot)
        assert agents.calls == [("delete", "beta".ljust(32, "0"))]
        assert [r.name for r in agents.records] == ["alpha"]
        app._redraw()
        assert app.strip.rows == 1
