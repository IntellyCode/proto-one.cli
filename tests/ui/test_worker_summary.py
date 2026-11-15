from jarvis.ui.worker_summary import WorkerSummary
from tests.ui.test_brain_reducer import worker


def summary(status: str, now: str = "", **fields) -> WorkerSummary:
    return WorkerSummary(worker(status).model_copy(update=fields), now)


def test_a_running_task_reads_its_digest_sentence():
    assert summary("running", "Reading budget.md.").text() == "Reading budget.md."
    assert summary("running").text() == "Starting up."
    assert summary("queued").text() == "Waiting for a free core."


def test_a_done_task_reads_the_sentence_spoken_for_it():
    done = summary("done", speech="The grant is due\nFriday.", detail="Long form.\n\nMore.")
    assert done.text() == "The grant is due Friday."


def test_a_done_task_without_speech_reads_the_first_paragraph_of_its_detail():
    assert summary("done", detail="Long form\nhere.\n\nMore.").text() == "Long form here."
    assert summary("done").text() == "Finished."


def test_a_failed_task_names_its_error_and_a_cancelled_one_says_so():
    assert summary("failed", error="TimeoutError: slow").text() == (
        "Stopped with an error: TimeoutError: slow"
    )
    assert summary("cancelled").text() == "Cancelled."
