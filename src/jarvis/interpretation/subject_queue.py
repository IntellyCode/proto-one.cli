import asyncio
from collections.abc import Awaitable, Callable, Coroutine

from loguru import logger

from jarvis.interpretation.subject import Subject
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.tools import Act, Tool


class SubjectQueue:
    """Takes the finder's subjects and interprets them, at most `max_running` at once.

    `tool` is `interpret_subject`, which answers at once. Each name is taken once. A subject whose
    interpretation fails is logged and the others go on. Spent usage sets `usage_stopped`: waiting
    subjects stay uninterpreted and further ones are turned away. `subjects` holds those taken,
    by name, in order; `waiting` names those whose session is still to start and `running` those
    in a session.

    Args:
        interpret: Interprets one subject.
        start: Starts the task of one subject, such as `asyncio.TaskGroup.create_task`.
        max_running: The most interpretations at once.
    """

    def __init__(
        self,
        interpret: Callable[[Subject], Awaitable[None]],
        start: Callable[[Coroutine], object],
        max_running: int,
    ):
        self._interpret = interpret
        self._start = start
        self._places = asyncio.Semaphore(max_running)
        self.subjects: dict[str, Subject] = {}
        self.waiting: set[str] = set()
        self.running: set[str] = set()
        self.usage_stopped = False

    @property
    def tool(self) -> Tool:
        """Returns `interpret_subject`."""
        return Tool(
            "interpret_subject",
            "Hands one subject on to be thought through in a session of its own, which writes an "
            "essay on it. That session starts with none of what you have read: it has your words, "
            "the memory file, the earlier essay of the same name and the same reading tools. "
            "Answers at once; the essay is written while you go on. A subject that has an essay is "
            "handed on under that essay's name, exactly as the index of essays writes it; a new "
            "name means a new essay. Each name is taken once.",
            Subject,
            Act.LOOK,
            self._hand_on,
        )

    async def _hand_on(self, subject: Subject) -> str:
        if self.usage_stopped:
            return "Claude usage is spent, so no further subject is taken. You can end here."
        if subject.name in self.subjects:
            return f"{subject.name} is already handed on."
        self.subjects[subject.name] = subject
        self.waiting.add(subject.name)
        self._start(self._run(subject))
        return f"Handed on {subject.name}."

    async def _run(self, subject: Subject):
        async with self._places:
            self.waiting.discard(subject.name)
            if self.usage_stopped:
                return
            self.running.add(subject.name)
            try:
                await self._interpret(subject)
            except UsagePausedError as error:
                self.usage_stopped = True
                logger.warning("Interpretation of {} stopped: {}", subject.name, error)
            except Exception as error:
                logger.opt(exception=error).warning("Interpretation of {} failed", subject.name)
            finally:
                self.running.discard(subject.name)
