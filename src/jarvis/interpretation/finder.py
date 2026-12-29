from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.subject import Subject
from jarvis.memory.turn_log import TurnLog
from jarvis.notes import Notes
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.tools import Tool
from jarvis.transcript.conversation_reader import ConversationReader, OwnerExtent

PROMPT = "noticing"
JOB = "interpretation-find"
EFFORT = "high"


class Finder:
    """The session that reads how the two of them work together and hands on subjects.

    Its message holds the thread index, the interpretation index, the time of the last run, the
    subjects
    still untold, the time the conversation record begins, and how many pages the owner's words
    fill since the last run.

    Args:
        sessions: Opens the session.
        prompts: The prompt library, read at construction.
        notes: The threads and interpretations.
        reader: The conversation record by time, which counts the owner's pages.
        turns: The turn log.
        time: The time sense.
    """

    def __init__(
        self,
        sessions: ReadingSessions,
        prompts: PromptLibrary,
        notes: Notes,
        reader: ConversationReader,
        turns: TurnLog,
        time: TimeSense,
    ):
        self._sessions = sessions
        self._prompt = prompts.file(PROMPT)
        self._notes = notes
        self._reader = reader
        self._turns = turns
        self._time = time

    async def find(self, last_run: float | None, untold: list[Subject], hand_on: Tool):
        """Runs the session, which hands each subject to `hand_on`.

        Args:
            last_run: The start of the last finished run in epoch seconds, None before the first.
            untold: The subjects handed on before whose sessions failed.
            hand_on: The tool that takes a subject.

        Raises:
            UsagePausedError: When Claude usage is spent.
            TimeoutError: When the session runs too long.
            RuntimeError: When the session ends in an error result.
        """
        first = await self._turns.earliest_after(0.0, 1)
        extent = await self._reader.owner_extent(last_run or 0.0)
        sections = [
            f"# The threads\n{self._notes.index().strip() or 'none'}",
            f"# The interpretations\n{self._notes.interpretations.index() or 'none'}",
            "# The last run\n" + (self._moment(last_run) if last_run else "This is the first run."),
            *([self._still(untold)] if untold else []),
            "# The conversations begin\n"
            + (self._moment(first[0].t_start) if first else "There are none yet."),
            f"# His words\n{self._words(extent, last_run)}",
        ]
        await self._sessions.ask(self._prompt, sections, [hand_on], effort=EFFORT, job_id=JOB)

    def _still(self, untold: list[Subject]) -> str:
        lines = [
            f"- {subject.name}: {subject.subject} Where to look: {subject.where_to_look}"
            for subject in untold
        ]
        return (
            "# Still untold\nThese were handed on before and their sessions failed, so no "
            "interpretation tells them yet.\n" + "\n".join(lines)
        )

    def _moment(self, ts: float) -> str:
        return f"{self._time.local(ts):%Y-%m-%d %H:%M}"

    def _words(self, extent: OwnerExtent, last_run: float | None) -> str:
        when = "Since the last run" if last_run is not None else "In all"
        if extent.turns == 0:
            return f"{when}, he has said nothing on record."
        return (
            f"{when}, he has said {extent.turns} turns, which fill about {extent.pages} pages of "
            f"read_conversation with only_his_words, from {extent.first} to {extent.last}."
        )
