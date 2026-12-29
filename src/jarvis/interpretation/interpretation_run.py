import asyncio
import math
import time
from collections.abc import Callable

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.interpretation.finder import Finder
from jarvis.interpretation.interpreter import Interpreter
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.run_outcome import RunOutcome
from jarvis.interpretation.subject_queue import SubjectQueue
from jarvis.memory import MemoryStore
from jarvis.memory.conversation_reader import ConversationReader
from jarvis.notes import Notes
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

LAST_RUN = "interpretation.last_run_ts"
"""The `kv` key of the start of the last finished run, in epoch seconds."""


class InterpretationRun:
    """One background job that reads how the two of them work together and writes essays.

    A run brings the notes up to date with a memory pass, lets one finder session pick subjects,
    and gives each subject a session of its own that writes its essay, `max_running` at once.
    A run is finished when its finder ends and usage lasts; the start of the last finished run is
    kept in `kv`. The owner of this object runs one run at a time.

    Args:
        config: The configuration.
        gateway: The Claude gateway.
        memory: The stores of the conversation record and `kv`.
        notes: The memory file, the threads and the essays.
        learn: Starts a memory pass and returns its task, None while the pass is off.
        prompts: The prompt library.
        owner: The owner's name.
        time: The time sense.
        now: The clock, in epoch seconds.
    """

    def __init__(
        self,
        config: JarvisConfig,
        gateway: ClaudeGateway,
        memory: MemoryStore,
        notes: Notes,
        learn: Callable[[], asyncio.Task | None],
        prompts: PromptLibrary,
        owner: OwnerName,
        time: TimeSense,
        now: Callable[[], float] = time.time,
    ):
        self._reader = ConversationReader(
            memory.turns, memory.exchanges, time, owner, config.listen.name
        )
        self._sessions = ReadingSessions(config, gateway, self._reader, notes, owner, time, now)
        self._max_running = config.experimental.interpretation.max_running
        self._turns = memory.turns
        self._kv = memory.kv
        self._notes = notes
        self._learn = learn
        self._prompts = prompts
        self._owner = owner
        self._time = time
        self._now = now

    async def run(self, asked: bool) -> RunOutcome:
        """Runs once and returns what it did.

        Cancelling the run closes its sessions and leaves a started memory pass running; essays
        saved by then stay.

        Args:
            asked: Whether the owner asked for this run. A run he did not ask for opens no
                session when he has said nothing since the last finished run.
        """
        await self._memory_pass()
        started = self._now()
        stored = await self._kv.get(LAST_RUN)
        last_run = None if stored is None else float(stored)
        if not asked and last_run is not None and not await self._spoken_since(last_run):
            logger.debug("Interpretation skipped: nothing new since the last run")
            return RunOutcome(skipped=True)
        finder = Finder(
            self._sessions, self._prompts, self._notes, self._reader, self._turns, self._time
        )
        interpreter = Interpreter(self._sessions, self._prompts, self._notes, self._owner)
        search_failed = False
        async with asyncio.TaskGroup() as group:
            queue = SubjectQueue(interpreter.interpret, group.create_task, self._max_running)
            try:
                await finder.find(last_run, queue.tool)
            except UsagePausedError as error:
                queue.usage_stopped = True
                logger.warning("Interpretation finder stopped: {}", error)
            except Exception as error:
                search_failed = True
                logger.opt(exception=error).warning("Interpretation finder failed")
        outcome = RunOutcome(
            subjects=list(queue.subjects.values()),
            written=interpreter.written,
            failed=[name for name in queue.subjects if name not in interpreter.written],
            search_failed=search_failed,
            usage_stopped=queue.usage_stopped,
        )
        if not (search_failed or queue.usage_stopped):
            await self._kv.set(LAST_RUN, repr(started))
        logger.debug(
            "Interpretation run: subjects={} written={} failed={} usage_stopped={}",
            len(outcome.subjects),
            len(outcome.written),
            len(outcome.failed),
            outcome.usage_stopped,
        )
        return outcome

    async def _memory_pass(self):
        task = self._learn()
        if task is not None:
            await asyncio.wait({task})

    async def _spoken_since(self, since: float) -> bool:
        turns = await self._turns.between(since, math.inf)
        return any(turn.speaker == "user" for turn in turns)
