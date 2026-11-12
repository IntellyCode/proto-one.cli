from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from tests.reflection.fakes import NOW, FakeTasks, record, worker_event


def make(*records) -> tuple[TaskRouting, RoomLog, FakeTasks]:
    tasks = FakeTasks(list(records))
    log = RoomLog()
    return TaskRouting(tasks, log), log, tasks


def test_an_ended_task_of_system_two_enters_the_log_in_full():
    routing, log, _ = make()
    assert routing.consume(worker_event())
    [line] = log.pending()
    assert line.startswith("[Task]: K-1 done")
    assert "Smith wrote it." in line and "Smith, 2019, in full." in line
    assert "Sources: Methods/Smith2019.md" in line


def test_a_task_of_the_quick_self_stays_out_until_subscribed():
    routing, log, _ = make()
    assert not routing.consume(worker_event(started_by="quick"))
    routing.subscribe("K-1")
    assert routing.consume(worker_event(started_by="quick"))
    assert len(log.pending()) == 1
    assert not routing.consume(worker_event(started_by="quick"))


def test_a_task_that_has_not_ended_starts_no_pass():
    routing, log, _ = make()
    assert not routing.consume(worker_event(status="running"))
    assert log.pending() == []


def test_clear_drops_the_subscriptions():
    routing, _, _ = make()
    routing.subscribe("K-1")
    routing.clear()
    assert not routing.consume(worker_event(started_by="quick"))


def test_tally_lists_each_open_task():
    routing, _, _ = make(
        record("K-1", "running", "quick"),
        record("K-2", "queued", "reflection"),
        record("K-3", "done", "quick"),
    )
    routing.subscribe("K-1")
    first, second = routing.tally(NOW)
    assert first == (
        "[Tasks]: K-1 | Who wrote the Smith paper? | answer, effort low | running for 20 s | "
        "started by the quick self | subscribed"
    )
    assert second.endswith("queued for 30 s | started by you")


def test_tally_states_an_empty_run():
    routing, _, _ = make()
    assert routing.tally(NOW) == ["[Tasks]: none queued or running"]


def test_listing_covers_ended_tasks():
    routing, _, _ = make(record("K-3", "done", "quick"))
    assert "K-3 |" in routing.listing(NOW) and "done" in routing.listing(NOW)
    assert make()[0].listing(NOW) == "No tasks have been started."


def test_restore_sets_the_subscriptions_that_snapshot_lists():
    routing, _, _ = make()
    routing.subscribe("K-2")
    routing.subscribe("K-1")
    assert routing.subscribed == ["K-1", "K-2"]
    again, _, _ = make()
    again.restore(routing.subscribed)
    assert again.consume(worker_event(started_by="quick"))
