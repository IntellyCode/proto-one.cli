import asyncio

from jarvis.contracts import AnswerUnit
from jarvis.turns.answer_queue import drop_answer_units


def items(queue: asyncio.Queue[object]) -> list[object]:
    return [queue.get_nowait() for _ in range(queue.qsize())]


async def test_every_answer_unit_leaves_the_queue():
    queue: asyncio.Queue[object] = asyncio.Queue()
    queue.put_nowait(AnswerUnit(text="One. "))
    queue.put_nowait(AnswerUnit(text="Two. "))
    drop_answer_units(queue)
    assert queue.empty()


async def test_an_end_marker_and_an_error_stay_in_order():
    queue: asyncio.Queue[object] = asyncio.Queue()
    end, error = object(), RuntimeError("failed")
    for item in (error, AnswerUnit(text="One. "), end, AnswerUnit(text="Two. ")):
        queue.put_nowait(item)
    drop_answer_units(queue)
    assert items(queue) == [error, end]


async def test_an_empty_queue_stays_empty():
    queue: asyncio.Queue[object] = asyncio.Queue()
    drop_answer_units(queue)
    assert queue.empty()
