import asyncio
import time
from collections.abc import Awaitable, Callable
from functools import partial

from loguru import logger
from pydantic import Field

from jarvis.config import JarvisConfig
from jarvis.contracts import Notice
from jarvis.ids import new_id
from jarvis.interpretation.interpretation_run import InterpretationRun
from jarvis.interpretation.night_clock import NightClock
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.run_report import RunReport
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.tools import Act, Args, Tool
from jarvis.transcript.conversation_reader import ConversationReader

PROMPT = "responder_interpretation"


class ShowInterpretation(Args):
    """The arguments of `show_interpretation`."""

    name: str = Field(description="The interpretation's name, as your interpretations are listed.")


class CloseInterpretation(Args):
    """The arguments of `close_interpretation`."""

    name: str = Field(description="The interpretation's name, as your interpretations are listed.")
    reason: str = Field(min_length=1, description="Why it is closed, in one sentence.")


class InterpretationRuns:
    """The runs that write the interpretations of how he and the owner work together.

    `tools` are System 1's `start_interpretation_run`, `stop_interpretation_run`,
    `interpretation_progress`, `show_interpretation` and `close_interpretation`, and
    `prompt_section` is its part of
    the session prompt. `run` starts a run each night. One run is under way at a time, beside the
    conversation; its end reaches System 1 as one `Notice`. A run the owner asked for always
    reports, a run of the night reports the interpretations it wrote, and a stopped run is told by
    the
    answer of the stop alone.

    Args:
        config: The configuration.
        gateway: The Claude gateway.
        memory: The stores of the conversation record and `kv`.
        notes: The memory file, the threads and the interpretations.
        prompts: The prompt library.
        owner: The owner's name.
        time_sense: The time sense.
        learn: Starts a memory pass and returns its task, None while the pass is off.
        publish: Publishes the notice of a run's end.
        open_file: Opens a file in the app the owner has for it.
        now: The clock, in epoch seconds.
        sleep: Waits the given seconds, between two looks of the night clock.
    """

    def __init__(
        self,
        config: JarvisConfig,
        gateway: ClaudeGateway,
        memory: MemoryStore,
        notes: Notes,
        prompts: PromptLibrary,
        owner: OwnerName,
        time_sense: TimeSense,
        learn: Callable[[], asyncio.Task | None],
        publish: Callable[[Notice], None],
        open_file: Callable[[str], Awaitable[object]],
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        reader = ConversationReader(
            memory.turns, memory.exchanges, time_sense, owner, config.listen.name
        )
        self._new_run = partial(
            InterpretationRun,
            sessions=ReadingSessions(config, gateway, reader, notes, owner, time_sense, now),
            reader=reader,
            memory=memory,
            notes=notes,
            prompts=prompts,
            time=time_sense,
            learn=learn,
            max_running=config.experimental.interpretation.max_running,
            now=now,
        )
        self._clock = NightClock(
            config.experimental.interpretation.at, config.time.zone, now, sleep
        )
        self._report = RunReport(notes.interpretations, owner, time_sense)
        self._gateway = gateway
        self._interpretations = notes.interpretations
        self._prompts = prompts
        self._time = time_sense
        self._publish = publish
        self._open_file = open_file
        self._now = now
        self._job: asyncio.Task[None] | None = None
        self._run: InterpretationRun | None = None
        self._by_owner = False
        self._since = 0.0
        self._ended: float | None = None

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list of System 1's five tools."""
        return [
            Tool(
                "start_interpretation_run",
                "Sets going your thinking about how the two of you work together: you pick the "
                "subjects worth it and write an interpretation on each. It answers at once and "
                "goes on beside the conversation; a [Status] line tells you what came of it.",
                {"type": "object", "properties": {}},
                Act.LOOK,
                self._start,
            ),
            Tool(
                "stop_interpretation_run",
                "Ends your thinking that is under way. Interpretations saved by then stay; the "
                "answer "
                "says what was written and what was left for the next run.",
                {"type": "object", "properties": {}},
                Act.LOOK,
                self._stop,
            ),
            Tool(
                "interpretation_progress",
                "Tells how far your thinking is: whether it is under way, since when, and which "
                "subjects are written, being thought through and waiting.",
                {"type": "object", "properties": {}},
                Act.LOOK,
                self._progress,
                reads=True,
            ),
            Tool(
                "show_interpretation",
                "Opens one of your interpretations on the screen, for reading and writing into.",
                ShowInterpretation,
                Act.LOOK,
                self._show,
            ),
            Tool(
                "close_interpretation",
                "Closes the subject of one of your interpretations, with the reason. The "
                "interpretation is kept.",
                CloseInterpretation,
                Act.LOOK,
                self._close,
            ),
        ]

    def prompt_section(self) -> str:
        """Returns the part of the session prompt about interpretations, with their index."""
        return (
            self._prompts.text(PROMPT).strip()
            + "\n\n"
            + (self._interpretations.index() or "You have written none yet.")
        )

    async def run(self):
        """Starts a run each night at the set time, until cancelled.

        Cancelling it also cancels the run under way, which closes its sessions and keeps the
        interpretations saved by then.
        """
        try:
            while True:
                await self._clock.night()
                if not self._running:
                    self._begin(asked=False)
        finally:
            if self._job is not None:
                self._job.cancel()
                await asyncio.gather(self._job, return_exceptions=True)

    @property
    def _running(self) -> bool:
        return self._job is not None and not self._job.done()

    def _begin(self, asked: bool):
        self._by_owner = asked
        self._since = self._now()
        self._run = self._new_run()
        self._job = asyncio.create_task(self._think(self._run, asked), name="interpretation_run")
        self._job.add_done_callback(self._note_end)

    def _note_end(self, job: asyncio.Task):
        self._ended = self._now()

    async def _think(self, run: InterpretationRun, asked: bool):
        """Runs once and publishes the report of how it ended."""
        try:
            outcome = await run.run(asked)
        except Exception:
            logger.exception("Interpretation run failed")
            outcome = None
        if not (run.asked or (outcome is not None and outcome.written)):
            return
        ended = self._now()
        self._publish(
            Notice(
                ts=ended,
                key=new_id("I"),
                kind="status",
                text=self._report.text(outcome, self._by_owner, ended),
            )
        )

    async def _start(self, args: dict) -> str:
        if self._running:
            self._run.asked = True
            return (
                f"Your thinking is already under way, since "
                f"{self._time.local(self._since):%A %H:%M}. A [Status] line tells you when it ends."
            )
        if not self._gateway.available:
            return self._gateway.refusal
        self._begin(asked=True)
        return "Your thinking has begun. A [Status] line tells you when it ends."

    async def _stop(self, args: dict) -> str:
        if not self._running:
            return self._report.idle(self._ended)
        self._job.cancel()
        await asyncio.wait({self._job})
        return self._report.stopped(self._run.progress())

    async def _progress(self, args: dict) -> str:
        if not self._running:
            return self._report.idle(self._ended)
        return self._report.progress(self._run.progress(), self._by_owner, self._since)

    async def _show(self, args: ShowInterpretation) -> str:
        interpretation = self._interpretations.find(args.name)
        if interpretation is None:
            raise ValueError(f"There is no interpretation named {args.name}.")
        await self._open_file(str(interpretation.path))
        return f"Opened the interpretation {interpretation.name}."

    async def _close(self, args: CloseInterpretation) -> str:
        return self._interpretations.close(args.name, args.reason)
