from jarvis.cores import CoreNames


def test_numbers_start_at_one_and_rise():
    cores = CoreNames()
    assert [cores.assign(task_id) for task_id in ("K-A", "K-B", "K-C")] == [
        "Core 1",
        "Core 2",
        "Core 3",
    ]


def test_a_freed_number_is_the_next_one_assigned():
    cores = CoreNames()
    for task_id in ("K-A", "K-B", "K-C"):
        cores.assign(task_id)
    cores.free("K-B")
    cores.free("K-A")
    assert cores.assign("K-D") == "Core 1"
    assert cores.assign("K-E") == "Core 2"
    assert cores.assign("K-F") == "Core 4"


def test_assigning_a_held_task_keeps_its_core():
    cores = CoreNames()
    cores.restore({"K-A": 1})
    assert cores.assign("K-A") == "Core 1"
    assert cores.assign("K-B") == "Core 2"


def test_freeing_a_task_without_a_core_changes_nothing():
    cores = CoreNames()
    cores.assign("K-A")
    cores.free("K-X")
    assert cores.snapshot() == {"K-A": 1}


def test_a_snapshot_restores_the_running_numbering():
    cores = CoreNames()
    cores.assign("K-A")
    cores.assign("K-B")
    cores.free("K-A")
    again = CoreNames()
    again.restore(cores.snapshot())
    assert again.assign("K-B") == "Core 2"
    assert again.assign("K-C") == "Core 1"
