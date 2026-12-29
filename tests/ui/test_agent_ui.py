import asyncio
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from rich.text import Text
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
    ToolAnswered,
    ToolCalled,
    TurnView,
    UserTextSubmitted,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_part import PARTS
from jarvis.ui.die_plate import _cores
from jarvis.ui.jarvis_tui import JarvisTui
from jarvis.ui.message_box import MessageBox
from jarvis.ui.palette import BRASS, WARM
from jarvis.ui.task_picker import columns_for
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

    async def delete(self, agent_id: str) -> None:
        """Logs a delete and drops the record."""
        self.calls.append(("delete", agent_id))
        self.records[:] = [r for r in self.records if r.agent_id != agent_id]


def entry(kind: str, **fields) -> AgentEntry:
    return AgentEntry(ts=0.0, kind=kind, **fields)


@asynccontextmanager
async def running(
    agents: FakeAgents | None,
    view: str = "tasks",
    size: tuple[int, int] = SIZE,
    clipboard: object | None = None,
) -> AsyncIterator[tuple[EventBus, JarvisTui, Pilot, list]]:
    bus = EventBus(asyncio.get_running_loop())
    published = bus.subscribe(UserTextSubmitted)
    sources = UiSources(
        turn=lambda: TurnView(state="idle"),
        connection_trouble=lambda: False,
        playing=lambda: False,
        chars_per_s=15.5,
        systems=lambda: {},
        agents=agents,
        clipboard=clipboard,
    )
    app = JarvisTui(bus, CONFIG, sources, "truecolor")
    async with app.run_test(size=size) as pilot:
        app._poll()
        app.show_view(view)
        await relayout(pilot)
        yield bus, app, pilot, published


def card_text(app: JarvisTui) -> list[str]:
    return [str(card.render()) for card in app.tasks.table.query("TaskCard")]


def row_text(app: JarvisTui) -> list[str]:
    return [str(row.render()) for row in app.tasks.table.query("TaskRow")]


def row_of(app: JarvisTui, agent_id: str):
    return next(r for r in app.tasks.table.query("TaskCard, TaskRow") if r.agent_id == agent_id)


async def quiet(app: JarvisTui, pilot: Pilot) -> None:
    """Waits for the app's agent workers, then lays the screen out for what they drew."""
    if pending := [w for w in app.workers if w.name != "bus"]:
        await app.workers.wait_for_complete(pending)
    await relayout(pilot)


async def open_selected(app: JarvisTui, pilot: Pilot) -> None:
    await pilot.press("enter")
    await quiet(app, pilot)


def alpha_beta() -> FakeAgents:
    return FakeAgents([record("alpha", 1), record("beta", 2, "idle")])


def selected(app: JarvisTui) -> str | None:
    return app.tasks.table.selected_id


async def test_the_view_says_so_without_agents():
    async with running(None) as (_, app, _, _):
        assert card_text(app) == []
        assert app.tasks.table.empty.display
    async with running(FakeAgents([])) as (_, app, _, _):
        assert app.tasks.table.empty.display


def test_cards_use_two_columns_from_120_cells():
    assert [columns_for(w) for w in (60, 119, 120, 240)] == [1, 1, 2, 2]


async def test_a_card_shows_header_goal_and_the_latest_activity_lines():
    agents = alpha_beta()
    agents.records[0].task = "Read the alpha page and summarise every section in detail. " * 8
    agents.records[1].questions = [
        AgentQuestion(question_id="q", ts=0.0, question="which tea?", blocking=False, default="a")
    ]
    alpha = agents.records[0].agent_id
    async with running(agents) as (bus, app, pilot, _):
        for entry_ in (
            entry("text", text="One found. Two found."),
            entry("tool_call", tool="safari_read_page", arguments={"url": "https://t.co"}),
            entry("text", text="Three found."),
            entry("text", text="Four found."),
        ):
            bus.publish(AgentOutput(ts=TS, agent_id=alpha, entry=entry_))
        await quiet(app, pilot)
        cards = card_text(app)
        assert len(cards) == 2
        first, beta = cards
        assert "which tea?" in beta
        first_card, beta_card = app.tasks.table.query("TaskCard")
        beta_title = Text.from_markup(beta_card.border_title).plain
        first_title = Text.from_markup(first_card.border_title).plain
        assert "Core 2 · Beta" in beta_title and "asks" in beta_title
        assert re.search(r"Core 1 · Alpha.*● running 1m0\ds", first_title)
        assert "One found" not in first and "Four found." in first
        assert "▸ safari_read_page  https://t.co" in first


async def test_a_card_click_selects_and_a_double_click_opens_the_agent():
    agents = alpha_beta()
    alpha, beta = agents.records[0].agent_id, agents.records[1].agent_id
    async with running(agents, size=(90, 60)) as (_, app, pilot, _):
        card = row_of(app, beta)
        assert row_of(app, alpha).has_class("-selected") and not card.has_class("-selected")
        await pilot.hover(card)
        await settle(pilot)
        assert card.is_mouse_over
        await pilot.click(card, offset=(10, 1))
        await settle(pilot)
        assert card.has_class("-selected")
        assert card.styles.border.top[1].hex.lower() == WARM.lower()
        assert not app.tasks.query_one("#agent-page").display
        await pilot.click(card, offset=(10, 1), times=2)
        await quiet(app, pilot)
        assert app.tasks.query_one("#agent-page").display
        assert app.query_one(MessageBox).placeholder == "type to Core 2"
        await pilot.press("escape")
        await settle(pilot)
        assert app.tasks.query_one("#table-page").display


async def test_the_pane_has_two_columns_of_cards_from_120_cells_and_one_below():
    async with running(alpha_beta(), size=(140, 42)) as (_, app, pilot, _):
        first, second = app.tasks.table.query("TaskCard")
        assert app.tasks.table.columns == 2 and first.region.y == second.region.y
        assert first.region.x < second.region.x
    async with running(alpha_beta(), size=(110, 42)) as (_, app, pilot, _):
        first, second = app.tasks.table.query("TaskCard")
        assert app.tasks.table.columns == 1 and first.region.x == second.region.x
        assert first.region.y < second.region.y


async def test_left_and_right_move_between_cards_and_ctrl_o_expands_the_selection():
    agents = five()
    ids = {r.name: r.agent_id for r in agents.records}
    async with running(agents, size=(140, 60)) as (_, app, pilot, _):
        assert selected(app) == ids["alpha"]
        await pilot.press("right")
        assert selected(app) == ids["beta"]
        await pilot.press("right")
        assert selected(app) == ids["beta"]
        await pilot.press("left")
        assert selected(app) == ids["alpha"]
        await pilot.press("down", "down")
        assert selected(app) == ids["old"]
        row = row_of(app, ids["old"])
        await pilot.press("ctrl+o")
        assert row.expanded
        await pilot.press("ctrl+o")
        assert not row.expanded


def five() -> FakeAgents:
    return FakeAgents(
        [
            record("alpha", 1),
            record("beta", 2),
            record("gamma", 3, "idle"),
            record("old", None, "idle", ended_ts=time.time() - 30),
            record("older", None, "stopped", ended_ts=time.time() - 3600),
        ]
    )


async def test_arrows_select_down_through_the_cards_into_recent_and_back():
    agents = five()
    ids = {r.name: r.agent_id for r in agents.records}
    async with running(agents, size=(90, 60)) as (_, app, pilot, _):
        order = app.tasks.table.row_ids
        assert [agents.record(i).name for i in order] == ["alpha", "beta", "gamma", "old", "older"]
        assert selected(app) == ids["alpha"]
        await pilot.press("down", "down", "down")
        assert selected(app) == ids["old"]
        await pilot.press("down", "down")
        assert selected(app) == ids["older"]
        await pilot.press("up", "up")
        assert selected(app) == ids["gamma"]


async def test_a_recent_item_shows_title_gist_and_finish_time_and_ctrl_o_expands_it():
    agents = five()
    agents.records[3].report = "Found it. More detail follows."
    old = agents.records[3].agent_id
    agents.records[3].report = "Found it. More detail follows.\n\nSecond paragraph."
    async with running(agents, size=(100, 60)) as (_, app, pilot, _):
        row = row_of(app, old)
        text = str(row.render())
        assert "✓ Old" in text and "Found it." in text and "More detail" not in text
        assert re.search(r"\d\d:\d\d$", text.split("\n")[0])
        await pilot.click(row, offset=(row.size.width - 6, 1))
        await settle(pilot)
        assert row.has_class("-selected") and not row.expanded
        await pilot.press("ctrl+o")
        await settle(pilot)
        assert row.expanded and "More detail follows." in str(row.render())
        assert "Second paragraph" in str(row.render())
        await pilot.press("ctrl+o")
        assert not row.expanded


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
        await quiet(app, pilot)
        text = "\n".join(card_text(app))
        assert "Second found. Third found." in text and "First found" not in text
        bus.publish(
            AgentOutput(
                ts=TS,
                agent_id=alpha,
                entry=entry(
                    "tool_call", tool="safari_read_page", arguments={"url": "https://t.co"}
                ),
            )
        )
        await quiet(app, pilot)
        assert "▸ safari_read_page  https://t.co" in "\n".join(card_text(app))


async def test_keys_call_the_agents_methods_on_the_selected_row():
    agents = alpha_beta()
    alpha, beta = (agents.records[0].agent_id, agents.records[1].agent_id)
    async with running(agents, size=(90, 60)) as (_, app, pilot, _):
        assert selected(app) == alpha
        await pilot.press("ctrl+x", "ctrl+k")
        await pilot.press("down")
        await pilot.press("ctrl+x")
        await quiet(app, pilot)
        assert agents.calls == [
            ("interrupt", alpha),
            ("stop", alpha),
            ("interrupt", beta),
        ]


async def test_a_recent_row_is_selected_by_a_click_and_acted_on_by_the_keys():
    agents = five()
    old = agents.records[3].agent_id
    async with running(agents, size=(100, 60)) as (_, app, pilot, _):
        row = row_of(app, old)
        await pilot.click(row, offset=(20, 0))
        await settle(pilot)
        assert selected(app) == old and row.has_class("-selected")
        assert app.tasks.query_one("#table-page").display
        await pilot.press("ctrl+x", "ctrl+k", "delete", "delete")
        await quiet(app, pilot)
        assert agents.calls == [("interrupt", old), ("stop", old), ("delete", old)]


async def test_a_double_click_on_a_recent_row_opens_it():
    agents = five()
    old = agents.records[3].agent_id
    async with running(agents, size=(100, 60)) as (_, app, pilot, _):
        await pilot.click(row_of(app, old), offset=(20, 0), times=2)
        await quiet(app, pilot)
        assert app.tasks.query_one("#agent-page").display


async def test_a_finished_agent_with_an_open_question_is_counted_as_asking():
    agents = five()
    old = agents.records[3]
    old.questions = [
        AgentQuestion(question_id="q", ts=0.0, question="Which?", blocking=True, default="a")
    ]
    async with running(agents) as (_, app, pilot, _):
        await quiet(app, pilot)
        assert app.state.asking == [old.agent_id]
        state = BrainState(agents=1, running_agents=["other"], asking=app.state.asking)
        assert state.working_count == 1


async def test_a_speaker_block_of_tool_lines_opens_on_the_label_row():
    agents = alpha_beta()
    agents.entry_list = [
        entry("message", text="go", sender="owner"),
        entry("tool_call", tool="Bash", arguments={"command": "ls"}, call_id="c1"),
        entry("tool_result", tool="Bash", text="file.txt", call_id="c1"),
        entry("tool_call", tool="Read", arguments={"path": "x"}, call_id="c2"),
        entry("tool_result", tool="Read", text="ok", call_id="c2"),
    ]
    async with running(agents) as (_, app, pilot, _):
        await open_selected(app, pilot)
        rows = [line.text.strip() for line in app.agent_view.lines if line.text.strip()]
        assert rows[0].startswith("You")
        assert rows[1].startswith("Core 1") and "▸ ✓ Bash" in rows[1]
        assert re.search(r"\d\d:\d\d$", rows[1]) and not re.search(r"\d\d:\d\d$", rows[2])
        assert rows[2].startswith("▸ ✓ Read")
        assert not any(row == "Core 1" for row in rows)


async def test_a_replayed_tool_first_turn_shows_its_own_time():
    agents = alpha_beta()
    then = datetime(2020, 3, 4, 7, 5).timestamp()
    agents.entry_list = [
        AgentEntry(ts=then, kind="tool_call", tool="Bash", arguments={}, call_id="c1"),
        AgentEntry(ts=then, kind="tool_result", tool="Bash", text="ok", call_id="c1"),
    ]
    async with running(agents) as (_, app, pilot, _):
        await open_selected(app, pilot)
        rows = [line.text.strip() for line in app.agent_view.lines if line.text.strip()]
        assert rows[0].startswith("Core 1") and "Bash" in rows[0] and rows[0].endswith("07:05")


async def test_the_title_heads_the_card_and_the_agent_view():
    agents = alpha_beta()
    agents.records[0].title = "Tea prices"
    async with running(agents) as (_, app, pilot, _):
        card = row_of(app, agents.records[0].agent_id)
        assert "Core 1 · Tea prices " in str(card.border_title)
        await open_selected(app, pilot)
        head = str(app.tasks.query_one("#agent-head").render())
        assert "Core 1 · Tea prices ·" in head


async def test_delete_asks_once_then_removes_the_agent():
    agents = FakeAgents([record("alpha", 1), record("beta", 2), record("gamma", 3)])
    beta = agents.records[1].agent_id
    async with running(agents, size=(90, 60)) as (_, app, pilot, _):
        await pilot.press("delete")
        await settle(pilot)
        assert agents.calls == []
        hint = str(app.tasks.query_one("#table-hint").render())
        assert "Delete Core 1?" in hint
        await pilot.press("down")
        await settle(pilot)
        assert "Delete Core" not in str(app.tasks.query_one("#table-hint").render())
        await pilot.press("backspace", "backspace")
        await quiet(app, pilot)
        assert agents.calls == [("delete", beta)]
        app._redraw()
        await settle(pilot)
        assert [r.name for r in agents.records] == ["alpha", "gamma"]
        assert len(card_text(app)) == 2


async def test_the_hint_lines_name_the_keys_in_the_picker_and_the_agent_view():
    async with running(alpha_beta()) as (_, app, pilot, _):
        hint = str(app.tasks.query_one("#table-hint").render())
        words = ("select", "double-click", "ctrl+o fold/unfold", "delete", "ctrl+x", "ctrl+k")
        for word in words:
            assert word in hint
        assert "resume" not in hint
        await open_selected(app, pilot)
        hint = str(app.tasks.query_one("#agent-hint").render())
        for word in ("esc back", "ctrl+x", "ctrl+o fold/unfold"):
            assert word in hint
        assert "resume" not in hint and "ctrl+e" not in hint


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
        assert "Jarvis: note" in printed and "▸ Bash(" in printed
        head = str(app.tasks.query_one("#agent-head").render())
        assert head.startswith("Core 1 · Alpha · ● running · sonnet medium")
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


async def test_input_in_the_view_goes_to_the_agent_and_keys_act_on_it():
    agents = alpha_beta()
    beta = agents.records[0].agent_id
    async with running(agents) as (_, app, pilot, published):
        await open_selected(app, pilot)
        await pilot.press(*"also check Y", "enter")
        await pilot.press("ctrl+x")
        await pilot.press("ctrl+k")
        await pilot.press(*"go on")
        await settle(pilot)
        assert agents.calls == [
            ("message", beta, "also check Y", "owner"),
            ("interrupt", beta),
            ("stop", beta),
        ]


async def test_the_tasks_tab_is_brass_while_an_agent_runs():
    agents = FakeAgents([record("alpha", 1)])
    async with running(agents, "brain") as (bus, app, pilot, _):
        tab = app.query_one("#tab-tasks")
        assert not tab.has_class("-working")
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=1))
        await settle(pilot)
        assert tab.has_class("-working")
        assert tab.styles.color.hex.lower() == BRASS.lower()
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="idle", running_count=0))
        await settle(pilot)
        assert not tab.has_class("-working")


async def test_working_counts_the_running_agents():
    state = BrainState()
    reducer = BrainReducer()
    event = AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=2)
    reducer.apply(state, event, 1.0)
    assert state.agents == 2 and state.lit_cores == [1]
    async with running(FakeAgents([record("alpha", 1)])) as (bus, app, pilot, _):
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=1))
        await settle(pilot)
        assert app.bar.word.endswith("working")
        bus.publish(AgentChanged(ts=TS, agent_id="a", core=1, status="running", running_count=2))
        await settle(pilot)
        assert app.bar.word.endswith("working")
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
            AgentChanged(ts=TS, agent_id=alpha.agent_id, core=1, status="starting", running_count=1)
        )
        await settle(pilot)
        assert app.transcript.printed == []
        calls = [
            ("agent_start", '{"task": "x"}', f"Core 1 (id {alpha.agent_id}) runs: alpha"),
            ("agent_message", '{"agent": "Core 2", "text": "hi"}', "Sent."),
            ("agent_read", '{"agent": "beta"}', "ok"),
            ("note", '{"text": "milk"}', "saved"),
        ]
        for number, (name, args, result) in enumerate(calls):
            bus.publish(
                ToolCalled(ts=TS, reply_id="U-1", call_id=f"k{number}", name=name, args=args)
            )
            bus.publish(
                ToolAnswered(
                    ts=TS, reply_id="U-1", call_id=f"k{number}", result=result, failed=False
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
            ToolCalled(
                ts=TS, reply_id="U-1", call_id="k9", name="agent_read", args='{"agent": "Core 1"}'
            )
        )
        bus.publish(
            ToolAnswered(
                ts=TS, reply_id="U-1", call_id="k9", result="Report: the tea is green", failed=False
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


async def test_the_agents_text_draws_as_markdown_and_the_owners_lines_stay_plain():
    agents = alpha_beta()
    agents.entry_list = [
        entry("message", text="- keep *this* plain", sender="owner"),
        entry(
            "text",
            text="Steps:\n\n- first item\n- second item\n\n```\nls -la\n```\nEnergy $E = mc^2$.",
        ),
    ]
    async with running(agents) as (_, app, pilot, _):
        await open_selected(app, pilot)
        lines = [line.text for line in app.agent_view.lines]
        text = "\n".join(lines)
        assert "- keep *this* plain" in text
        assert "•" in text and "first item" in text and "- first item" not in text
        assert "ls -la" in text and "```" not in text
        assert "E = mc²" in text and "$" not in text


async def test_the_back_button_returns_to_the_table_and_the_placeholder():
    async with running(alpha_beta()) as (_, app, pilot, _):
        await open_selected(app, pilot)
        await pilot.click("#agent-back")
        await quiet(app, pilot)
        assert app.tasks.query_one("#table-page").display
        assert not app.tasks.query_one("#agent-page").display
        assert app.query_one(MessageBox).placeholder.startswith("type to Jarvis")


async def test_an_interruption_marker_draws_as_a_dim_system_line_without_a_label():
    agents = alpha_beta()
    agents.entry_list = [
        entry("text", text="Looking."),
        entry("interrupted"),
        entry("text", text="Back."),
    ]
    async with running(agents) as (_, app, pilot, _):
        await open_selected(app, pilot)
        rows = [line.text.strip() for line in app.agent_view.lines if line.text.strip()]
    assert rows[1] == "✕ interrupted"
    assert rows[0].startswith("Core") and rows[2].startswith("Core")


async def test_a_click_on_the_brief_folds_it_alone_and_ctrl_o_folds_everything():
    agents = alpha_beta()
    agents.records[0].task = "brief words " * 60
    agents.entry_list = [
        entry("tool_call", tool="Read", call_id="c1"),
        entry("tool_result", tool="Read", call_id="c1", text="result text"),
    ]
    async with running(agents, size=(200, 60)) as (_, app, pilot, _):
        await open_selected(app, pilot)
        await relayout(pilot)
        brief = app.tasks.query_one("#agent-brief")
        folded = brief.region.height
        await pilot.click("#agent-brief")
        await relayout(pilot)
        assert brief.region.height > folded
        assert not any("result text" in text for text in app.agent_view.printed)
        await pilot.click("#agent-brief")
        await relayout(pilot)
        assert brief.region.height == folded
        await pilot.press("ctrl+o")
        await relayout(pilot)
        assert brief.region.height > folded
        assert any("result text" in text for text in app.agent_view.printed)
