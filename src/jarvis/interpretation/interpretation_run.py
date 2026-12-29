import asyncio
import math
import time
from collections.abc import Callable

from loguru import logger
from pydantic import TypeAdapter

from jarvis.config import JarvisConfig
from jarvis.interpretation.finder import Finder
from jarvis.interpretation.interpreter import Interpreter
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.run_outcome import RunOutcome
from jarvis.interpretation.run_progress import RunProgress
from jarvis.interpretation.subject import Subject
from jarvis.interpretation.subject_queue import SubjectQueue
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.transcript.conversation_reader import ConversationReader

LAST_RUN = "interpretation.last_run_ts"
"""The `kv` key of the start of the last finished run, in epoch seconds."""
UNTOLD = "interpretation.untold"
"""The `kv` key of the subjects whose sessions failed and that no essay tells yet, as JSON."""
SUBJECTS = TypeAdapter(list[Subject])


class InterpretationRun:
    """One background job that reads how the two of them work together and writes essays.

    A run brings the notes up to date with a memory pass, lets one finder session pick subjects,
    and gives each subject a session of its own that writes its essay, `max_running` at once.
    A run is finished when its finder ends, usage lasts and some subject handed on got its essay
    or none was handed on; the start of the last finished run is kept in `kv`, and so are the
    subjects whose sessions failed, which the next finder is told. A cancelled run is unfinished,
    and its subjects without an essay are kept in the same way. `progress` tells where the
    subjects of the run stand. The owner of this object runs one run at a time.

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
        self._finding = True
        self._queue: SubjectQueue | None = None
        self._interpreter: Interpreter | None = None

    def progress(self) -> RunProgress:
        """Returns where the subjects of the run under way, or of the last run, stand."""
        queue, interpreter = self._queue, self._interpreter
        if queue is None or interpreter is None:
            return RunProgress()
        left = [
            name
            for name in queue.subjects
            if name not in interpreter.written and name not in interpreter.dropped
        ]
        return RunProgress(
            finding=self._finding,
            written=self._written(interpreter),
            working=[name for name in left if name in queue.running],
            waiting=[name for name in left if name in queue.waiting],
            missing=[name for name in left if name not in queue.running | queue.waiting],
        )

    async def run(self, asked: bool) -> RunOutcome:
        """Runs once and returns what it did.

        Cancelling the run closes its sessions and leaves a started memory pass running; essays
        saved by then stay, and the subjects without one are kept for the next finder.

        Args:
            asked: Whether the owner asked for this run. A run he did not ask for opens no
                session when, since the last finished run, he has said nothing and written into
                no essay.
        """
        self._finding, self._queue, self._interpreter = True, None, None
        await self._memory_pass()
        started = self._now()
        stored = await self._kv.get(LAST_RUN)
        last_run = None if stored is None else float(stored)
        if not (asked or last_run is None or await self._news_since(last_run)):
            logger.debug("Interpretation skipped: nothing new since the last run")
            return RunOutcome(skipped=True)
        finder = Finder(
            self._sessions, self._prompts, self._notes, self._reader, self._turns, self._time
        )
        interpreter = Interpreter(self._sessions, self._prompts, self._notes, self._owner)
        untold = SUBJECTS.validate_json(await self._kv.get(UNTOLD) or "[]")
        search_failed = False
        try:
            async with asyncio.TaskGroup() as group:
                queue = SubjectQueue(interpreter.interpret, group.create_task, self._max_running)
                self._queue, self._interpreter = queue, interpreter
                try:
                    await finder.find(last_run, untold, queue.tool)
                except UsagePausedError as error:
                    queue.usage_stopped = True
                    logger.warning("Interpretation finder stopped: {}", error)
                except Exception as error:
                    search_failed = True
                    logger.opt(exception=error).warning("Interpretation finder failed")
                self._finding = False
        except asyncio.CancelledError:
            outcome = self._outcome(queue, interpreter, search_failed)
            await self._keep_untold(untold, outcome, interpreter)
            raise
        outcome = self._outcome(queue, interpreter, search_failed)
        all_failed = bool(outcome.failed) and len(outcome.failed) == len(outcome.subjects)
        finished = not (search_failed or queue.usage_stopped or all_failed)
        if finished:
            await self._kv.set(LAST_RUN, repr(started))
        await self._keep_untold([] if finished else untold, outcome, interpreter)
        logger.debug(
            "Interpretation run: subjects={} written={} failed={} usage_stopped={}",
            len(outcome.subjects),
            len(outcome.written),
            len(outcome.failed),
            outcome.usage_stopped,
        )
        return outcome

    def _outcome(
        self, queue: SubjectQueue, interpreter: Interpreter, search_failed: bool
    ) -> RunOutcome:
        """Returns what the run has done by now."""
        written = self._written(interpreter)
        return RunOutcome(
            subjects=list(queue.subjects.values()),
            written=written,
            rewritten=[name for name in written if name in interpreter.rewritten],
            failed=[
                name
                for name in queue.subjects
                if name not in interpreter.written and name not in interpreter.dropped
            ],
            search_failed=search_failed,
            usage_stopped=queue.usage_stopped,
        )

    def _written(self, interpreter: Interpreter) -> list[str]:
        return [name for name in interpreter.written if not self._is_closed(name)]

    async def _memory_pass(self):
        task = self._learn()
        if task is not None:
            await asyncio.wait({task})

    async def _news_since(self, since: float) -> bool:
        """Returns whether the owner said something or wrote into an essay since `since`."""
        turns = await self._turns.between(since, math.inf)
        said = any(turn.speaker == "user" for turn in turns)
        return said or self._notes.essays.written_since(since)

    def _is_closed(self, name: str) -> bool:
        essay = self._notes.essays.find(name)
        return essay is not None and essay.folder == "closed"

    async def _keep_untold(
        self, earlier: list[Subject], outcome: RunOutcome, interpreter: Interpreter
    ):
        """Stores `earlier` and the failed subjects of `outcome`, without those settled now."""
        untold = {subject.name: subject for subject in [*earlier, *outcome.subjects]}
        kept = {subject.name for subject in earlier} | set(outcome.failed)
        settled = set(interpreter.written) | interpreter.dropped
        await self._kv.set(
            UNTOLD,
            SUBJECTS.dump_json(
                [subject for name, subject in untold.items() if name in kept - settled]
            ).decode(),
        )
