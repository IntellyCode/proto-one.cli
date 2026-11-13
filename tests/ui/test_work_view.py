from jarvis.contracts import MaintenanceFinished
from jarvis.ui.pulse_panel import PulsePanel
from jarvis.ui.work_view import WorkView
from jarvis.ui.worker_picker import WorkerPicker
from tests.contracts.samples import TS
from tests.ui.test_worker_picker import relayout, running, text_of, worker


async def test_the_page_shows_the_pulse_above_the_workers_with_a_count():
    async with running() as (bus, app, pilot):
        bus.publish(worker("K-1", TS, status="done"))
        bus.publish(worker("K-2", TS + 1))
        app.show_view("work")
        await relayout(pilot)
        page = app.query_one(WorkView)
        head = text_of(page.query_one("#workers-head"))
        assert "Workers" in head and "2 in all · 1 at work" in head
        assert page.pulse.region.y < page.query_one(WorkerPicker).region.y


async def test_an_empty_page_says_where_workers_will_appear():
    async with running() as (bus, app, pilot):
        app.show_view("work")
        await relayout(pilot)
        empty = app.query_one("#workers-empty")
        assert empty.display and "No workers yet" in text_of(empty)
        bus.publish(worker("K-1"))
        await relayout(pilot)
        assert not empty.display


async def test_a_short_page_folds_the_cards_and_leaves_the_workers_room():
    async with running(size=(100, 24)) as (bus, app, pilot):
        for k in range(5):
            bus.publish(worker(f"K-{k}", TS + k))
        bus.publish(MaintenanceFinished(ts=TS, role="verifier", job_id="J", summary="Checked.",
                                        cost_usd=None))
        app.show_view("work")
        await relayout(pilot)
        await relayout(pilot)
        assert app.query_one(WorkView).pulse._folded
        assert app.query_one(WorkerPicker).size.height >= 8


async def test_a_tall_page_shows_the_full_cards():
    async with running(size=(130, 42)) as (bus, app, pilot):
        app.show_view("work")
        await relayout(pilot)
        panel = app.query_one(PulsePanel)
        assert not panel._folded
        assert "Ready for what you say next." in text_of(panel)
