import pytest

from jarvis.sleep.task_state_guard import TaskStateGuard
from tests.sleep.samples import TIDE_TASKS

STALE = (
    "Two queued research tasks (the model comparison and the cross-wiki spring tide study) are "
    "still open, and no mood signal was recorded."
)


@pytest.mark.parametrize(
    "sentence",
    [
        STALE,
        "The earlier comparison of the two tide models is still running too.",
        "Both questions remain pending.",
        "The worker task stays queued.",
    ],
)
def test_open_task_claim_fails_when_every_task_is_finished(sentence):
    finished = [TIDE_TASKS[0], TIDE_TASKS[1].model_copy(update={"status": "cancelled"})]
    assert TaskStateGuard().fails(sentence, finished)


@pytest.mark.parametrize(
    "sentence",
    [
        "Jarvis answered both questions.",
        "The deeper discussion has not started and stays open.",
        "The research task is done.",
    ],
)
def test_sentence_without_open_state_and_task_word_passes(sentence):
    assert not TaskStateGuard().fails(sentence, TIDE_TASKS)


@pytest.mark.parametrize("status", ["queued", "running", "failed"])
def test_open_task_claim_passes_while_a_task_is_unfinished(status):
    tasks = [TIDE_TASKS[0], TIDE_TASKS[1].model_copy(update={"status": status})]
    assert not TaskStateGuard().fails(STALE, tasks)


def test_open_task_claim_passes_a_conversation_without_tasks():
    assert not TaskStateGuard().fails(STALE, [])
