from textual.geometry import Region
from textual.widgets import ContentSwitcher

from jarvis.contracts import MaintenanceFinished, WorkerStream
from jarvis.ui.palette import BRASS
from jarvis.ui.worker_picker import WorkerPicker
from jarvis.ui.worker_row import SELECTED, WorkerRow
from tests.contracts.samples import TS
from tests.ui.test_worker_picker import relayout, running, settle, text_of, worker


async def test_a_row_reads_in_sentences_with_its_status_once():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", core="Core 2", model="sonnet"))
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 2", seq=1, kind="text",
                                 text="Reading the budget."))
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="Core 2", seq=2, kind="call",
                                 text="Read /Users/x/grants/b.md"))
        app.show_view("work")
        await relayout(pilot)
        row = text_of(app.query_one(WorkerRow))
        assert "Core 2" in row and "Reading the budget. Now reading b.md." in row
        assert row.count("running") == 1
        for raw in ("/Users", "{", "[", "confidence"):
            assert raw not in row


async def test_a_done_row_shows_the_spoken_result_and_the_word_done_once():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="done", speech="The grant is due Friday."))
        app.show_view("work")
        await relayout(pilot)
        row = text_of(app.query_one(WorkerRow))
        assert "The grant is due Friday." in row
        assert row.count("done") == 1


async def test_the_detail_is_folded_until_the_status_column_is_clicked():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="done", speech="The grant is due Friday.",
                           detail="The long form of the result.", sources=["a.md", "b.md"],
                           model="sonnet"))
        app.show_view("work")
        await relayout(pilot)
        row = app.query_one(WorkerRow)
        assert "2 sources" not in text_of(row) and not row.expanded
        await pilot.click(WorkerRow, offset=(row.size.width - 6, 0))
        await relayout(pilot)
        assert row.expanded
        assert "high effort · sonnet · 2 sources" in text_of(row)
        assert app.query_one(ContentSwitcher).current == "work"
        await pilot.click(WorkerRow, offset=(row.size.width - 6, 0))
        await relayout(pilot)
        assert not row.expanded and "2 sources" not in text_of(row)


async def test_a_click_on_the_status_column_of_any_line_folds_the_row():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="done", speech="The grant is due Friday.",
                           summary="done: What is due?", sources=["a.md"]))
        app.show_view("work")
        await relayout(pilot)
        row = app.query_one(WorkerRow)
        app.query_one(WorkerPicker).focus()
        for line in (1, 2):
            await pilot.press("right")
            await relayout(pilot)
            assert row.expanded
            await pilot.click(WorkerRow, offset=(row.size.width - 6, line))
            await relayout(pilot)
            assert not row.expanded
            assert app.query_one(ContentSwitcher).current == "work"


async def test_an_expanded_row_names_the_question_above_the_result():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="done", speech="The grant is due Friday.",
                           summary="done: What is due?"))
        app.show_view("work")
        await relayout(pilot)
        row = app.query_one(WorkerRow)
        assert "Asked:" not in text_of(row)
        app.query_one(WorkerPicker).focus()
        await pilot.press("right")
        await relayout(pilot)
        lines = text_of(row).splitlines()
        assert "Asked: What is due?" in lines[0]
        assert "The grant is due Friday." in lines[1]


async def test_the_selected_row_wears_brass_and_no_blue():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", TS))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await relayout(pilot)
        second, first = app.query(WorkerRow)
        assert second.has_class("-selected") and not first.has_class("-selected")
        assert second.styles.background.hex.lower() == SELECTED
        assert text_of(second).lstrip().startswith("▌")
        assert any(
            segment.style is not None and segment.style.color is not None
            and segment.style.color.get_truecolor().hex == BRASS
            for strip in second.render_lines(Region(0, 0, second.size.width, 1))
            for segment in strip
        )


async def test_a_row_redraws_only_when_its_worker_changes():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", TS))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await relayout(pilot)
        counts = {"K-1": 0, "K-2": 0}
        for row in app.query(WorkerRow):

            def counted(row=row, redraw=row.redraw) -> None:
                counts[row.task_id] += 1
                redraw()

            row.redraw = counted
        bus.publish(MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J", summary="2 gists",
                                        cost_usd=None))
        await settle(pilot)
        assert counts == {"K-1": 0, "K-2": 0}
        bus.publish(WorkerStream(ts=TS, task_id="K-1", core="worker", seq=1, kind="call",
                                 text="Read /a/b.md"))
        await settle(pilot)
        assert counts == {"K-1": 1, "K-2": 0}
