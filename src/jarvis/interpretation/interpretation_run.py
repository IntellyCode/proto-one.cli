import asyncio
from collections.abc import Callable

from loguru import logger
from pydantic import TypeAdapter

from jarvis.interpretation.finder import Finder
from jarvis.interpretation.interpreter import Interpreter
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.run_state import RunState
from jarvis.interpretation.subject import Subject
from jarvis.interpretation.subject_queue import SubjectQueue
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.transcript.conversation_reader import ConversationReader

LAST_RUN = "interpretation.last_run_ts"
"""The `kv` key of the start of the last finished run, in epoch seconds."""
UNTOLD = "interpretation.untold"
"""The `kv` key of the subjects whose sessions failed and no interpretation tells yet, as JSON."""
SUBJECTS = TypeAdapter(list[Subject])


class InterpretationRun:
    """One background job that reads how the two of them work together and writes interpretations.

    A run brings the notes up to date with a memory pass, lets one finder session pick subjects,
    and gives each subject a session of its own that writes its interpretation, `max_running` at
    once.
    A run is finished when its finder ends, usage lasts and some subject handed on got its
    interpretation
    or none was handed on; the start of the last finished run is kept in `kv`, and so are the
    subjects whose sessions failed, which the next finder is told. A cancelled run is unfinished,
    and its subjects without an interpretation are kept in the same way. `progress` tells where the
    run
    stands. The owner of this object runs one run at a time.

    `asked` is whether the owner asked for this job or about it; he may ask while it runs.

    Args:
        sessions: Opens the sessions.
        reader: The conversation record by time.
        memory: The stores of the conversation record and `kv`.
        notes: The memory file, the threads and the interpretations.
        prompts: The prompt library.
        time: The time sense.
        learn: Starts a memory pass and returns its task, None while the pass is off.
        max_running: The most interpretations written at once.
        now: The clock, in epoch seconds.
    """

    def __init__(
        self,
        *,
        sessions: ReadingSessions,
        reader: ConversationReader,
        memory: MemoryStore,
        notes: Notes,
        prompts: PromptLibrary,
        time: TimeSense,
        learn: Callable[[], asyncio.Task | None],
        max_running: int,
        now: Callable[[], float],
    ):
        self._sessions = sessions
        self._reader = reader
        self._turns = memory.turns
        self._kv = memory.kv
        self._notes = notes
        self._prompts = prompts
        self._time = time
        self._learn = learn
        self._max_running = max_running
        self._now = now
        self._state = RunState()
        self.asked = False

    def progress(self) -> RunState:
        """Returns where the run under way, or the last run, stands.

        A subject whose interpretation is closed by now stands as dropped.
        """
        state = self._state.model_copy(deep=True)
        for name in state.written:
            interpretation = self._notes.interpretations.find(name)
            if interpretation is not None and interpretation.closed:
                state.stands[name] = "dropped"
        return state

    async def run(self, asked: bool) -> RunState:
        """Runs once and returns what it did.

        Cancelling the run closes its sessions and leaves a started memory pass running;
        interpretations
        saved by then stay, and the subjects without one are kept for the next finder.

        Args:
            asked: Whether the owner asked for this run. A run he has not asked for or about
                opens no session when he has said nothing since the last finished run.
        """
        self.asked = self.asked or asked
        self._state = state = RunState()
        await self._memory_pass()
        started = self._now()
        stored = await self._kv.get(LAST_RUN)
        last_run = None if stored is None else float(stored)
        if not (last_run is None or (await self._turns.owner_words(last_run)).turns or self.asked):
            logger.debug("Interpretation skipped: nothing new since the last run")
            state.skipped = True
            return self.progress()
        finder = Finder(
            self._sessions, self._prompts, self._notes, self._reader, self._turns, self._time
        )
        interpreter = Interpreter(self._sessions, self._prompts, self._notes, state)
        untold = SUBJECTS.validate_json(await self._kv.get(UNTOLD) or "[]")
        try:
            async with asyncio.TaskGroup() as group:
                queue = SubjectQueue(
                    interpreter.interpret, group.create_task, self._max_running, state
                )
                try:
                    await finder.find(last_run, untold, queue.tool)
                except UsagePausedError as error:
                    state.usage_stopped = True
                    logger.warning("Interpretation finder stopped: {}", error)
                except Exception as error:
                    state.search_failed = True
                    logger.opt(exception=error).warning("Interpretation finder failed")
                state.finding = False
        except asyncio.CancelledError:
            await self._keep_untold(untold, state)
            raise
        all_failed = bool(state.failed) and len(state.failed) == len(state.subjects)
        finished = not (state.search_failed or state.usage_stopped or all_failed)
        if finished:
            await self._kv.set(LAST_RUN, repr(started))
        await self._keep_untold([] if finished else untold, state)
        logger.debug(
            "Interpretation run: subjects={} written={} failed={} usage_stopped={}",
            len(state.subjects),
            len(state.written),
            len(state.failed),
            state.usage_stopped,
        )
        return self.progress()

    async def _memory_pass(self):
        task = self._learn()
        if task is not None:
            await asyncio.wait({task})

    async def _keep_untold(self, earlier: list[Subject], state: RunState):
        """Stores `earlier` and the failed subjects of `state`, without those settled now."""
        untold = {subject.name: subject for subject in [*earlier, *state.subjects]}
        kept = ({subject.name for subject in earlier} | set(state.failed)) - state.settled
        await self._kv.set(
            UNTOLD,
            SUBJECTS.dump_json(
                [subject for name, subject in untold.items() if name in kept]
            ).decode(),
        )
