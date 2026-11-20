from textual.widgets import ContentSwitcher

from jarvis.contracts import WorkerStream
from jarvis.ui.worker_picker import WorkerPicker
from jarvis.ui.worker_row import WorkerRow
from tests.contracts.samples import TS
from tests.ui.test_worker_picker import relayout, running, text_of, worker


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
    ended = worker("K-1", status="done", speech="The grant is due Friday.")
    async with running(recent=[ended]) as (bus, app, pilot):
        app.show_view("work")
        await relayout(pilot)
        row = text_of(app.query_one(WorkerRow))
        assert "The grant is due Friday." in row
        assert row.count("done") == 1


async def test_an_ended_row_without_a_core_names_itself_by_its_question():
    ended = worker("K-01M7WS1", status="done", core="", speech="Due Friday.",
                   summary="done: read the grant budget and report")
    async with running(recent=[ended]) as (bus, app, pilot):
        app.show_view("work")
        await relayout(pilot)
        row = text_of(app.query_one(WorkerRow))
        assert "read the grant budget and report" in row and "K-01M7WS1" not in row
        assert "done" in row and "Due Friday." not in row


async def test_a_waiting_row_reads_with_you():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="waiting", speech="The slide is tidy."))
        app.show_view("work")
        await relayout(pilot)
        row = text_of(app.query_one(WorkerRow))
        assert "The slide is tidy." in row
        assert "with you" in row


async def test_the_detail_is_folded_until_the_status_column_is_clicked():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="waiting", speech="The grant is due Friday.",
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


async def test_an_expanded_row_names_the_question_above_the_result():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", status="waiting", speech="The grant is due Friday.",
                           summary="waiting: What is due?"))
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
