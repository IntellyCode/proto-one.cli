import asyncio

from jarvis.bus import EventBus
from jarvis.contracts import WorkerNotice
from jarvis.workers.worker_questions import THINK_RESULT, WorkerQuestions


class FakeSession:
    """A session stand-in holding only its waiting-question count."""

    def __init__(self):
        self.questions = 0


class FakePort:
    """A `WorkerPool.message` stand-in recording its calls."""

    def __init__(self):
        self.messages: list[tuple[str, str]] = []

    async def message(self, task_id: str, text: str) -> str:
        """Records the message and returns the line the caller reads."""
        self.messages.append((task_id, text))
        return f"Sent to {task_id}."


def questions_for(
    session: FakeSession, bus: EventBus | None = None, message=None
) -> WorkerQuestions:
    return WorkerQuestions(
        lambda task_id: session,
        bus if bus is not None else EventBus(asyncio.get_running_loop()),
        message,
    )


async def test_a_question_is_recorded_and_returns_the_fallback_at_once():
    bus = EventBus(asyncio.get_running_loop())
    notices = aiter(bus.subscribe(WorkerNotice))
    questions = questions_for(FakeSession(), bus)
    reply = await questions.ask("K-1", "Core 1", "Which edition?")
    assert reply == THINK_RESULT
    [question] = questions.open("K-1")
    assert (question.task_id, question.core, question.text) == (
        "K-1",
        "Core 1",
        "Which edition?",
    )
    assert question.question_id.startswith("Q-")
    notice = await asyncio.wait_for(anext(notices), 1.0)
    assert (notice.kind, notice.task_id, notice.question_id) == (
        "question",
        "K-1",
        question.question_id,
    )
    assert notice.text == "Which edition?"


async def test_answer_sends_the_message_through_the_port():
    session = FakeSession()
    port = FakePort()
    questions = questions_for(session, message=port.message)
    await questions.ask("K-1", None, "Which edition?")
    assert await questions.answer("K-1", "The 2019 edition.") is True
    assert port.messages == [("K-1", "The answer to your question: The 2019 edition.")]


async def test_answer_resolves_the_oldest_question_first():
    session = FakeSession()
    port = FakePort()
    questions = questions_for(session, message=port.message)
    await questions.ask("K-1", None, "Which edition?")
    await questions.ask("K-1", None, "Which volume?")
    await questions.answer("K-1", "The 2019 edition.")
    assert [question.text for question in questions.open("K-1")] == ["Which volume?"]
    assert port.messages == [("K-1", "The answer to your question: The 2019 edition.")]


async def test_cancel_clears_a_waiting_question():
    session = FakeSession()
    questions = questions_for(session)
    await questions.ask("K-1", None, "Which edition?")
    questions.cancel("K-1")
    assert questions.open("K-1") == []
    assert await questions.answer("K-1", "The 2019 edition.") is False


async def test_a_question_carries_the_owner_mark():
    bus = EventBus(asyncio.get_running_loop())
    notices = aiter(bus.subscribe(WorkerNotice))
    questions = WorkerQuestions(
        lambda task_id: FakeSession(),
        bus,
        None,
        owner=lambda task_id: task_id == "K-1",
    )
    await questions.ask("K-1", "Core 1", "Which year?")
    first = await asyncio.wait_for(anext(notices), 1.0)
    assert first.by_owner is True
    await questions.ask("K-2", "Core 2", "Which year?")
    second = await asyncio.wait_for(anext(notices), 1.0)
    assert second.by_owner is False


async def test_an_approval_question_carries_its_action_id():
    bus = EventBus(asyncio.get_running_loop())
    notices = aiter(bus.subscribe(WorkerNotice))
    questions = questions_for(FakeSession(), bus)
    await questions.ask("K-1", "Core 1", "Yes?", "Q-9", "A-7")
    notice = await asyncio.wait_for(anext(notices), 1.0)
    assert notice.action_id == "A-7"
    assert questions.open("K-1")[0].action_id == "A-7"


async def test_an_approval_question_reaches_system_1_in_an_owner_round():
    bus = EventBus(asyncio.get_running_loop())
    notices = aiter(bus.subscribe(WorkerNotice))
    questions = WorkerQuestions(
        lambda task_id: FakeSession(),
        bus,
        owner=lambda task_id: True,
    )
    await questions.ask("K-1", "Core 1", "Yes?", action_id="A-7")
    first = await asyncio.wait_for(anext(notices), 1.0)
    assert first.by_owner is False
    await questions.ask("K-1", "Core 1", "Which year?")
    second = await asyncio.wait_for(anext(notices), 1.0)
    assert second.by_owner is True


async def test_answer_skips_approval_questions():
    port = FakePort()
    questions = questions_for(FakeSession(), message=port.message)
    await questions.ask("K-1", None, "Yes?", action_id="A-7")
    await questions.ask("K-1", None, "Which file?")
    assert await questions.answer("K-1", "the PDF") is True
    assert port.messages == [("K-1", "The answer to your question: the PDF")]
    [question] = questions.open("K-1")
    assert question.action_id == "A-7"


async def test_resolve_removes_only_that_question_and_sends_nothing():
    session = FakeSession()
    port = FakePort()
    questions = questions_for(session, message=port.message)
    await questions.ask("K-1", None, "Which edition?", "Q-1")
    await questions.ask("K-1", None, "Which volume?", "Q-2")
    assert session.questions == 2
    assert questions.resolve("K-1", "Q-2") is True
    assert [question.question_id for question in questions.open("K-1")] == ["Q-1"]
    assert session.questions == 1
    assert port.messages == []
    assert questions.resolve("K-1", "Q-2") is False
