from jarvis.reflection.room_log import RoomLog
from jarvis.reflection.task_routing import TaskRouting
from tests.reflection.fakes import NOW, FakeTasks, record, worker_event, worker_notice


def make(*records, last_step=None) -> tuple[TaskRouting, RoomLog, FakeTasks]:
    tasks = FakeTasks(list(records))
    log = RoomLog()
    return TaskRouting(tasks, log, last_step=last_step), log, tasks


def test_an_ended_task_of_system_two_enters_the_log_in_full():
    routing, log, _ = make()
    assert routing.consume(worker_event())
    [line] = log.pending()
    assert line.startswith("[Task]: K-1 done")
    assert "Smith wrote it." in line and "Smith, 2019, in full." in line
    assert "Sources: Methods/Smith2019.md" in line


def test_an_owner_round_result_of_a_system_2_task_logs_without_a_pass():
    routing, log, _ = make()
    event = worker_event(started_by="reflection", status="done").model_copy(
        update={"by_owner": True}
    )
    assert not routing.consume(event)
    [line] = log.pending()
    assert "K-1" in line


def test_the_task_line_carries_the_evidence_note_and_the_missing_quotes():
    routing, log, _ = make()
    event = worker_event().model_copy(
        update={
            "evidence_note": "2 of 3 quotes found in their files",
            "evidence_misses": [
                "Methods/Smith2019.md:4: quote absent from the file: The urns."
            ],
        }
    )
    assert routing.consume(event)
    [line] = log.pending()
    assert line == (
        "[Task]: K-1 done (effort low, model sonnet): Smith wrote the paper.\n"
        "Smith wrote it.\nSmith, 2019, in full.\n"
        "Sources: Methods/Smith2019.md\n"
        "2 of 3 quotes found in their files\n"
        "Quotes the files lack:\n"
        "Methods/Smith2019.md:4: quote absent from the file: The urns."
    )


def test_a_task_of_the_quick_self_stays_out_until_subscribed():
    routing, log, _ = make()
    assert not routing.consume(worker_event(started_by="quick"))
    routing.subscribe("K-1")
    assert routing.consume(worker_event(started_by="quick"))
    assert len(log.pending()) == 1
    assert not routing.consume(worker_event(started_by="quick"))


def test_a_waiting_round_of_a_subscribed_task_logs_and_keeps_the_subscription():
    routing, log, _ = make()
    routing.subscribe("K-1")
    assert routing.consume(worker_event(started_by="quick", status="waiting"))
    [line] = log.pending()
    assert line.startswith("[Task]: K-1 waiting")
    assert routing.subscribed == ["K-1"]
    assert routing.consume(worker_event(started_by="quick"))
    assert routing.subscribed == []


def test_a_quiet_event_logs_nothing_and_starts_no_pass():
    routing, log, _ = make()
    routing.subscribe("K-1")
    quiet = worker_event(started_by="quick").model_copy(update={"quiet": True})
    assert not routing.consume(quiet)
    assert log.pending() == []
    assert routing.subscribed == ["K-1"]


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
        "[Tasks]: K-1 | Who wrote the Smith paper? | effort low, model sonnet | running for 20 s | "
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


def test_a_quiet_notice_enters_the_room_and_starts_a_pass():
    routing, log, _ = make()
    assert routing.notice(worker_notice(text="K-1 quiet for 5 min; last step: none yet"))
    [line] = log.pending()
    assert line == "[Task]: K-1 quiet for 5 min; last step: none yet"


def test_a_question_notice_enters_as_a_worker_question_line():
    routing, log, _ = make()
    assert routing.notice(worker_notice(kind="question", text="Which file?"))
    [line] = log.pending()
    assert line == "[Worker question]: K-1 (Core 1) asks: Which file?"


def test_an_owner_round_question_reaches_no_pass_and_no_line():
    routing, log, _ = make()
    assert not routing.notice(worker_notice(kind="question", by_owner=True))
    assert log.pending() == []


def test_an_owner_message_notice_enters_without_starting_a_pass():
    routing, log, _ = make()
    assert not routing.notice(
        worker_notice(kind="owner_message", text="Maya wrote to Core 1: go on")
    )
    [line] = log.pending()
    assert line == "[Task]: Maya wrote to Core 1: go on"


def test_the_tally_shows_the_last_step():
    routing, _, _ = make(
        record("K-1", "running", "quick"),
        last_step=lambda task_id: (NOW - 5.0, "Read notes/a.md"),
    )
    [line] = routing.tally(NOW)
    assert line.endswith("| last step 5 s ago: Read notes/a.md")


def test_restore_sets_the_subscriptions_that_snapshot_lists():
    routing, _, _ = make()
    routing.subscribe("K-2")
    routing.subscribe("K-1")
    assert routing.subscribed == ["K-1", "K-2"]
    again, _, _ = make()
    again.restore(routing.subscribed)
    assert again.consume(worker_event(started_by="quick"))
