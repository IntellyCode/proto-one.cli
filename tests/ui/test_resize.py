import re

from jarvis.ui.status_bar import margin_for
from jarvis.ui.task_card import CARD_LINES
from tests.ui.test_agent_ui import FakeAgents, entry, record, running

LONG = "word " * 60
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
WIDTHS = (200, 150, 120, 100, 90, 60, 130, 200)


def audit(app, width: int) -> list[str]:
    """Returns the screen rows with a wrong length, a control character or text in the margin."""
    margin = margin_for(width)
    strips = app.screen._compositor.render_strips()
    bad = []
    for y, strip in enumerate(strips):
        text = strip.text
        if len(text) != width or CONTROLS.search(text):
            bad.append(f"row {y}: {text!r}")
        elif 4 < y < len(strips) - 4 and text[width - margin :].strip():
            bad.append(f"row {y}: margin {text[width - margin :]!r}")
    return bad


async def test_the_transcript_keeps_its_text_inside_the_column_while_the_window_resizes():
    async with running(FakeAgents([]), "transcript", (200, 40)) as (_, app, pilot, _):
        view = app.transcript
        view.add_turn("You", "tab\there \x1b[31mred\x1b[0m cr\rover " + LONG, stamp="14:02")
        view.add_turn("Jarvis", LONG * 2, stamp="14:03")
        view.add_tool("Bash", '{"cmd": "ls"}', "a\tb\x1b[1mbold\x1b[0m\rXX " * 20)
        view.add("system line " * 30, dim=True)
        view.toggle_all_tools()
        for width in WIDTHS:
            await pilot.resize_terminal(width, 40)
            await pilot.pause(0.3)
            assert audit(app, width) == []


async def test_tasks_and_the_agent_view_keep_their_text_inside_the_column_on_resize():
    agents = FakeAgents([record("alpha", 1), record("beta", 2), record("old", None, "idle")])
    agents.entry_list = [entry("text", text=LONG * 2), entry("message", text=LONG, sender="owner")]
    async with running(agents, "tasks", (200, 40)) as (_, app, pilot, _):
        for width in WIDTHS:
            await pilot.resize_terminal(width, 40)
            await pilot.pause(0.3)
            assert audit(app, width) == []
        await app._open_agent(agents.records[0].agent_id)
        for width in WIDTHS:
            await pilot.resize_terminal(width, 40)
            await pilot.pause(0.3)
            assert audit(app, width) == []


async def test_an_expanded_card_pushes_down_only_its_own_column():
    names = ("alpha", "beta", "gamma", "delta")
    agents = FakeAgents([record(name, core) for core, name in enumerate(names, start=1)])
    agents.records[0].task = "x"
    ids = {r.name: r.agent_id for r in agents.records}
    async with running(agents, "tasks", (200, 60)) as (_, app, pilot, _):
        app._summaries.note(ids["alpha"], entry("text", text="long thought. " * 80))
        await pilot.pause(0.3)
        table = app.tasks.table
        by_id = {c.agent_id: c for c in table.query("TaskCard")}
        cards = {name: by_id[agent_id] for name, agent_id in ids.items()}
        before = {n: c.region.y for n, c in cards.items()}
        assert before["alpha"] == before["beta"] and before["gamma"] == before["delta"]
        assert {c.region.height for c in cards.values()} == {CARD_LINES + 2}
        table._select(ids["alpha"])
        await pilot.press("ctrl+o")
        await pilot.pause(0.3)
        after = {n: c.region.y for n, c in cards.items()}
        assert cards["alpha"].region.height == 2 * (CARD_LINES + 2)
        assert {cards[n].region.height for n in ("beta", "gamma", "delta")} == {CARD_LINES + 2}
        assert after["gamma"] == before["gamma"] + CARD_LINES + 2
        assert after["beta"] == before["beta"] and after["delta"] == before["delta"]
