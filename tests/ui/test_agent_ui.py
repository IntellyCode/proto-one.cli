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
    ExchangeRecorded,
    TurnView,
    UserTextSubmitted,
)
from jarvis.ui.action_bar import ActionBar
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import PARTS
from jarvis.ui.die_plate import _cores
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.message_box import MessageBox
from jarvis.ui.palette import BRASS
from jarvis.ui.task_cards import columns_for
from jarvis.ui.ui_sources import UiSources
from tests.contracts.samples import TS
from tests.ui.test_jarvis_tui import CONFIG, SIZE, relayout, settle


def record(name: str, core: int | None, status: str = "running", **fields) -> AgentRecord:
    return AgentRecord(
        agent_id=name.ljust(32, "0"),
        name=name,
        core=core,
        task=f"Read the {name} page. Then summarise it.",
        model="sonnet",
        effort="medium",
        status=status,
        started_ts=time.time() - 65 + (core or 0),
        **fields,
    )


class FakeAgents:
    """The owner-facing `Agents` API over a list of records, logging every action."""

    def __init__(self, records: list[AgentRecord]) -> None:
        self.records = records
        self.entry_list: list[AgentEntry] = []
        self.calls: list[tuple] = []

    def snapshot(self) -> list[AgentRecord]:
        """Returns the records, newest first."""
        return sorted(self.records, key=lambda r: r.started_ts, reverse=True)

    def record(self, agent_id: str) -> AgentRecord:
        """Returns one record."""
        for r in self.records:
            if r.agent_id == agent_id:
                return r
        raise ValueError(f"No agent {agent_id!r}")

    def resolve(self, ref: str) -> str:
        """Returns the id of the agent `ref` names by name or by `Core N`."""
        for r in self.records:
            if ref in (r.name, r.label):
                return r.agent_id
        raise ValueError(f"{ref!r} names 0 agents")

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
    agents: FakeAgents | None, view: str = "tasks", size: tuple[int, int] = SIZE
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
    async with app.run_test(size=size) as pilot:
        app._poll()
        app.show_view(view)
        await relayout(pilot)
        yield bus, app, pilot, published


def card_text(app: JarvisTui) -> list[str]:
    return str(app.tasks.table.render()).split("\n")


def press_button(app: JarvisTui, operation: str, bar: str = "table") -> None:
    widget = app.tasks.table_bar if bar == "table" else app.tasks.agent_bar
    widget.post_message(ActionBar.Pressed(operation))


async def open_selected(app: JarvisTui, pilot: Pilot) -> None:
    await pilot.press("enter")
    await settle(pilot)
    await settle(pilot)


def alpha_beta() -> FakeAgents:
    return FakeAgents([record("alpha", 1), record("beta", 2, "idle")])


def selected(app: JarvisTui) -> str | None:
    return app.tasks.table.selected_id


async def test_the_view_says_so_without_agents():
    async with running(None) as (_, app, _, _):
        assert card_text(app) == ["No agents yet."]
    async with running(FakeAgents([])) as (_, app, _, _):
        assert card_text(app) == ["No agents yet."]


def test_cards_use_two_columns_from_a_hundred_cells():
    assert [columns_for(w) for w in (60, 99, 100, 140)] == [1, 1, 2, 2]


async def test_the_cards_show_core_name_status_time_task_and_summary_in_two_columns():
    agents = alpha_beta()
    agents.records[1].questions = [
        AgentQuestion(question_id="q", ts=0.0, question="which tea?", blocking=False, default="a")
    ]
    async with running(agents) as (_, app, pilot, _):
        await relayout(pilot)
        rows = card_text(app)
        assert app.tasks.table.columns == 2 and rows[0].count("╭") == 2
        assert rows[1].split()[:6] == ["│", "●", "Core", "1", "alpha", "running"]
        assert "Core 2  beta  idle" in rows[1]
        assert "Read the alpha page." in rows[2] and "Then summarise" not in rows[2]
        assert "asks: which tea?" in "\n".join(rows)


async def test_a_narrow_pane_has_one_column_and_the_second_card_below_the_first():
    async with running(alpha_beta(), size=(90, 42)) as (_, app, pilot, _):
        await relayout(pilot)
        rows = card_text(app)
        assert app.tasks.table.columns == 1 and rows[0].count("╭") == 1
        assert "Core 1" in rows[1] and "Core 2" in rows[7]


async def test_arrows_select_across_columns_then_down_into_the_recent_rows():
    agents = FakeAgents(
        [
            record("alpha", 1),
            record("beta", 2),
            record("gamma", 3),
            record("old", None, "idle", ended_ts=time.time() - 30),
            record("older", None, "stopped", ended_ts=time.time() - 3600),
        ]
    )
    ids = {r.name: r.agent_id for r in agents.records}
    async with running(agents) as (_, app, pilot, _):
        assert selected(app) == ids["alpha"]
        await pilot.press("right")
        assert selected(app) == ids["beta"]
        await pilot.press("right")
        assert selected(app) == ids["beta"]
        await pilot.press("left", "down")
        await settle(pilot)
        assert selected(app) == ids["gamma"]
        await pilot.press("down")
        assert selected(app) == ids["old"]
        await pilot.press("down", "down")
        assert selected(app) == ids["older"]
        await pilot.press("up", "up")
        assert selected(app) == ids["gamma"]
        text = "\n".join(card_text(app))
        assert "Recent · 2" in text and text.index("old ") < text.index("older")
        assert "finished 30s ago" in text and "finished 1h00m ago" in text


async def test_a_recent_agent_opens_with_enter_and_resumes_with_r():
    agents = FakeAgents([record("old", None, "idle", ended_ts=time.time() - 30)])
    old = agents.records[0].agent_id
    async with running(agents) as (_, app, pilot, _):
        await pilot.press("r")
        await settle(pilot)
        assert agents.calls == [("resume", old, "Continue.", "owner")]
        await open_selected(app, pilot)
        assert app.tasks.query_one("#agent-page").display
        head = str(app.tasks.query_one("#agent-head").render())
        assert head.startswith("● old")


async def test_the_summary_follows_the_agents_output():
    agents = alpha_beta()
    alpha = agents.records[0].agent_id
    async with running(agents) as (bus, app, pilot, _):
        bus.publish(
            AgentOutput(
                ts=TS,
                agent_id=alpha,
                entry=entry("text", text="First found. Second found. Third found."),
            )
        )
        await settle(pilot)
        await settle(pilot)
        text = "\n".join(card_text(app))
        assert "Second found. Third found." in text and "First found" not in text
        bus.publish(
            AgentOutput(
                ts=TS,
                agent_id=alpha,
                entry=entry("tool_call", tool="safari_read_page", arguments={"url": "https://t.co"}),
            )
        )
        await settle(pilot)
        await settle(pilot)
        assert "safari read page https://t.co" in "\n".join(card_text(app))


async def test_keys_call_the_agents_methods_on_the_selected_card():
    agents = alpha_beta()
    beta, alpha = (agents.records[1].agent_id, agents.records[0].agent_id)
    async with running(agents) as (_, app, pilot, _):
        await pilot.press("i", "s", "r")
        await pilot.press("right")
        await pilot.press("i")
        await settle(pilot)
        await settle(pilot)
        assert agents.calls == [
            ("interrupt", alpha),
            ("stop", alpha),
            ("resume", alpha, "Continue.", "owner"),
            ("interrupt", beta),
        ]


async def test_buttons_call_the_agents_methods():
    agents = alpha_beta()
    alpha = agents.records[0].agent_id
    async with running(agents) as (_, app, pilot, _):
        for operation in ("interrupt", "stop", "resume"):
            press_button(app, operation)
        await settle(pilot)
        await settle(pilot)
        assert agents.calls == [
            ("interrupt", alpha),
            ("stop", alpha),
            ("resume", alpha, "Continue.", "owner"),
        ]
        bar = app.tasks.table_bar
        x = next(i for i in range(60) if bar.operation_at(i) == "stop")
        await pilot.click("#table-bar", offset=(x, 0))
        await settle(pilot)
        assert agents.calls[-1] == ("stop", alpha)


async def test_delete_asks_once_then_removes_the_agent_by_key_and_by_button():
    agents = FakeAgents([record("alpha", 1), record("beta", 2), record("gamma", 3)])
    alpha = agents.records[0].agent_id
    beta = agents.records[1].agent_id
    async with running(agents) as (_, app, pilot, _):
        await pilot.press("delete")
        await settle(pilot)
        assert agents.calls == []
        hint = str(app.tasks.query_one("#table-hint").render())
        assert "Delete Core 1?" in hint
        await pilot.press("right")
        await settle(pilot)
        assert "Delete Core" not in str(app.tasks.query_one("#table-hint").render())
        await pilot.press("backspace", "backspace")
        await settle(pilot)
        await settle(pilot)
        assert agents.calls == [("delete", beta)]
        app._redraw()
        assert [r.name for r in agents.records] == ["alpha", "gamma"]
        press_button(app, "delete")
        await settle(pilot)
        assert agents.calls == [("delete", beta)]
        press_button(app, "delete")
        await settle(pilot)
        await settle(pilot)
        assert agents.calls[-1] == ("delete", alpha)


async def test_the_table_hint_names_the_keys():
    async with running(alpha_beta()) as (_, app, _, _):
        hint = str(app.tasks.query_one("#table-hint").render())
        for word in ("select", "open", "interrupt", "stop", "resume", "delete"):
            assert word in hint


async def test_the_view_shows_core_labels_and_tools_and_esc_returns_to_the_table():
    agents = alpha_beta()
    agents.entry_list = [
        entry("message", text="go", sender="owner"),
        entry("text", text="working on it"),
        entry("message", text="note", sender="jarvis"),
        entry("tool_call", tool="Bash", arguments={"command": "ls"}, call_id="c1"),
        entry("tool_result", tool="Bash", text="file.txt", call_id="c1"),
    ]
    async with running(agents) as (bus, app, pilot, _):
        await open_selected(app, pilot)
        assert app.tasks.query_one("#agent-page").display
        assert not app.tasks.query_one("#table-page").display
        printed = "\n".join(app.agent_view.printed)
        assert "You: go" in printed and "Core 1: working on it" in printed
        assert "beta" not in printed
        assert "Jarvis: note" in printed and "▸ Bash(" in printed
        head = str(app.tasks.query_one("#agent-head").render())
        assert head.startswith("● Core 1") and "alpha" in head
        hint = str(app.tasks.query_one("#agent-hint").render())
        assert "esc back" in hint and "ctrl+x interrupt" in hint
        bus.publish(
            AgentOutput(
                ts=TS, agent_id=agents.records[0].agent_id, entry=entry("text", text="later")
            )
        )
        for _ in range(3):
            await settle(pilot)
        assert "Core 1: later" in "\n".join(app.agent_view.printed)
        await pilot.press("escape")
        await settle(pilot)
        assert app.tasks.query_one("#table-page").display
        assert not app.tasks.query_one("#agent-page").display
        assert app.focused is app.tasks.table


async def test_input_in_the_view_goes_to_the_agent_and_keys_and_buttons_act_on_it():
    agents = alpha_beta()
    alpha = agents.records[0].agent_id
    async with running(agents) as (_, app, pilot, published):
        await open_selected(app, pilot)
        await pilot.press(*"also check Y", "enter")
        await pilot.press("ctrl+x")
        await pilot.press("ctrl+k")
        await pilot.press(*"go on", "ctrl+e")
        press_button(app, "interrupt", "agent")
        await settle(pilot)
        assert agents.calls == [
            ("message", alpha, "also check Y", "owner"),
            ("interrupt", alpha),
            ("stop", alpha),
            ("resume", alpha, "go on", "owner"),
            ("interrupt", alpha),
        ]
        press_button(app, "delete", "agent")
        press_button(app, "delete", "agent")
        await settle(pilot)
        await settle(pilot)
        assert agents.calls[-1] == ("delete", alpha)
        assert app.tasks.query_one("#table-page").display


async def test_the_tasks_tab_is_brass_while_an_agent_runs():
    agents = FakeAgents([record("alpha", 1)])
    async with running(agents, "brain") as (bus, app, pilot, _):
        tab = app.query_one("#tab-tasks")
        assert not tab.has_class("-working")
        bus.publish(
            AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=1)
        )
        await settle(pilot)
        assert tab.has_class("-working")
        assert tab.styles.color.hex.lower() == BRASS.lower()
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="idle", running_count=0))
        await settle(pilot)
        assert not tab.has_class("-working")


async def test_working_counts_the_running_agents():
    state = BrainState()
    reducer = BrainReducer(show_partials=True)
    event = AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=2)
    reducer.apply(state, event, 1.0)
    assert state.agents == 2 and state.lit_cores == [1]
    async with running(FakeAgents([record("alpha", 1)])) as (bus, app, pilot, _):
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=1))
        await settle(pilot)
        assert app.bar.word.endswith("working")
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=2))
        await settle(pilot)
        assert app.bar.word.endswith("working 2")
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="idle", running_count=0))
        await settle(pilot)
        assert "working" not in app.bar.word


PARTS_GPU = next(part for part in PARTS if part.function == "hands")


def lit_tiles(lit: list[int]) -> set[int]:
    hit: set[int] = set()
    interior = [(3 * k, 0, 31 + (k % 4 + 0.5) * 5.5, 9 + (k // 4 + 0.5) * 6) for k in range(16)]
    _cores(PARTS_GPU, interior, lit, 0, lambda sx, sy, color: hit.add(sx // 3))
    return hit


async def test_the_gpu_lights_the_tiles_of_the_running_cores_by_number():
    assert lit_tiles([2, 4]) == {1, 3}
    state = BrainState(running_agents=["a", "c"], cores={"a": 5, "b": 1, "c": 2})
    assert lit_tiles(state.lit_cores) == {1, 4}


async def test_the_transcript_holds_no_agent_lines_and_names_cores_in_tool_blocks():
    agents = alpha_beta()
    alpha = agents.records[0]
    async with running(agents, "transcript") as (bus, app, pilot, _):
        bus.publish(
            AgentChanged(
                ts=TS, agent_id=alpha.agent_id, core=1, status="starting", running_count=1
            )
        )
        await settle(pilot)
        assert app.transcript.printed == []
        bus.publish(
            ExchangeRecorded(
                ts=TS,
                conversation_id="c",
                turn_id="t",
                lines=[
                    '[Action]: agent_start({"task": "x"}) -> '
                    f"Core 1 (id {alpha.agent_id}) runs: alpha",
                    '[Action]: agent_message({"agent": "Core 2", "text": "hi"}) -> Sent.',
                    '[Action]: agent_read({"agent": "beta"}) -> ok',
                    '[Action]: note({"text": "milk"}) -> saved',
                ],
            )
        )
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "▸ agent_start · Core 1(" in printed
        assert "▸ agent_message · Core 2(" in printed
        assert "▸ agent_read · Core 2(" in printed
        assert "▸ note(" in printed
        bus.publish(AgentFinished(ts=TS, agent_id=alpha.agent_id, name="alpha", report="done"))
        await settle(pilot)
        app.transcript.toggle_all_tools()
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "Core 1 finished" in printed and "runs: alpha" not in printed
        bus.publish(
            ExchangeRecorded(
                ts=TS,
                conversation_id="c",
                turn_id="t2",
                lines=['[Action]: agent_read({"agent": "Core 1"}) -> Report: the tea is green'],
            )
        )
        await settle(pilot)
        app.transcript.toggle_all_tools()
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "▾ agent_read · Core 1(" in printed and "Report: the tea is green" in printed
        question = AgentQuestion(
            question_id="q1", ts=0.0, question="which?", blocking=False, default="a"
        )
        bus.publish(AgentAsked(ts=TS, agent_id=alpha.agent_id, name="alpha", question=question))
        bus.publish(
            AgentChanged(ts=TS, agent_id=alpha.agent_id, core=1, status="stopped", running_count=0)
        )
        await settle(pilot)
        printed = "\n".join(app.transcript.printed)
        assert "Core 1 stopped" in printed and "which?" not in printed


async def test_the_placeholder_names_the_open_agent_and_returns_on_esc():
    async with running(alpha_beta()) as (_, app, pilot, _):
        field = app.query_one(MessageBox)
        assert field.placeholder.startswith("type to Jarvis")
        await open_selected(app, pilot)
        assert field.placeholder == "type to Core 1"
        await pilot.press("escape")
        await settle(pilot)
        assert field.placeholder.startswith("type to Jarvis")


async def test_the_recent_list_follows_directly_under_the_cards():
    agents = FakeAgents([record("alpha", 1), record("old", None, "idle", ended_ts=time.time() - 9)])
    async with running(agents) as (_, app, pilot, _):
        await relayout(pilot)
        rows = card_text(app)
        assert rows[5].startswith("╰") and rows[6] == "Recent · 1" and "old" in rows[7]
