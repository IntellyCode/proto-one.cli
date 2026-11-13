import asyncio

from jarvis.contracts import AnswerUnit


def drop_answer_units(queue: asyncio.Queue[object]):
    """Removes every `AnswerUnit` waiting in `queue` and keeps its other items in order."""
    kept = []
    while not queue.empty():
        item = queue.get_nowait()
        if not isinstance(item, AnswerUnit):
            kept.append(item)
    for item in kept:
        queue.put_nowait(item)
