from jarvis.reflection.room_log import RoomLog


def test_pending_returns_lines_after_the_cursor():
    log = RoomLog()
    log.append(["a", "b"])
    assert log.pending() == ["a", "b"]
    log.advance(2)
    log.append(["c"])
    assert log.pending() == ["c"]


def test_advance_by_part_keeps_the_rest_pending():
    log = RoomLog()
    log.append(["a", "b", "c"])
    log.advance(1)
    assert log.pending() == ["b", "c"]


def test_clear_returns_the_cursor_to_zero():
    log = RoomLog()
    log.append(["a"])
    log.advance(1)
    log.clear()
    log.append(["b"])
    assert log.pending() == ["b"]


def test_a_repeated_task_line_is_kept_once_across_passes():
    log = RoomLog()
    log.append(["[Task]: K-1 done", "[Person: Maya]: Hello."])
    log.advance(2)
    log.append(["[Task]: K-1 done", "[Memory]: M-1", "[Person: Maya]: Hello."])
    assert log.pending() == ["[Memory]: M-1", "[Person: Maya]: Hello."]


def test_context_hearing_and_task_lines_drop_their_repeats():
    log = RoomLog()
    log.append(["[Context]: date", "[Hearing]: hm", "[Task]: K-1 done"])
    log.append(["[Context]: date", "[Hearing]: hm", "[Task]: K-1 done", "[Action]: Read"])
    log.append(["[Said aloud]: Hi.", "[Said aloud]: Hi."])
    assert log.pending() == [
        "[Context]: date",
        "[Hearing]: hm",
        "[Task]: K-1 done",
        "[Action]: Read",
        "[Said aloud]: Hi.",
        "[Said aloud]: Hi.",
    ]
