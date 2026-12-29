from jarvis.interpretation.interpretation_tools import InterpretationTools
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.run_state import RunState
from jarvis.interpretation.subject import Subject
from jarvis.notes import Notes
from jarvis.personality.prompt_library import PromptLibrary

PROMPT = "interpretation"
EFFORT = "medium"


class Interpreter:
    """The sessions that each think one subject through and write its interpretation.

    A session's message holds the subject, where to look, the thread index and the earlier
    interpretation
    of that name whole. The state of the run takes a subject as written or rewritten once its
    interpretation is saved, and as dropped when the owner closed the interpretation while the
    session ran and
    nothing was saved.

    Args:
        sessions: Opens the sessions.
        prompts: The prompt library, read at construction.
        notes: The threads and interpretations.
        state: The state of the run.
    """

    def __init__(
        self,
        sessions: ReadingSessions,
        prompts: PromptLibrary,
        notes: Notes,
        state: RunState,
    ):
        self._sessions = sessions
        self._prompt = prompts.file(PROMPT)
        self._notes = notes
        self._state = state

    async def interpret(self, subject: Subject):
        """Runs the session of `subject`, which saves the interpretation of that name.

        An interpretation saved counts as written however the session ends.

        Raises:
            UsagePausedError: When Claude usage is spent.
            TimeoutError: When the session runs too long.
            RuntimeError: When the session ends in an error result, or without a save while the
                interpretation stayed open to writing.
        """
        draft = self._notes.interpretations.draft(subject.name)
        tools = InterpretationTools(draft)
        earlier = self._notes.interpretations.find(subject.name)
        sections = [
            f"# The subject\n{subject.name}: {subject.subject}",
            f"# Where to look\n{subject.where_to_look}",
            f"# The threads\n{self._notes.index().strip() or 'none'}",
        ]
        if earlier is not None:
            sections.append(
                f"# The earlier interpretation, in {earlier.folder}\n{earlier.text.strip()}"
            )
        try:
            await self._sessions.ask(
                self._prompt,
                sections,
                tools.tools,
                effort=EFFORT,
                job_id=f"interpretation-{subject.name}",
            )
        finally:
            if tools.saved:
                self._state.put(subject.name, "written" if earlier is None else "rewritten")
        if not tools.saved:
            if not draft.closed_meanwhile:
                raise RuntimeError("The session ended with no interpretation saved")
            self._state.put(subject.name, "dropped")
