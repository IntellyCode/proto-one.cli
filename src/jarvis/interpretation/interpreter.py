from jarvis.interpretation.essay_tools import EssayTools
from jarvis.interpretation.reading_sessions import ReadingSessions
from jarvis.interpretation.subject import Subject
from jarvis.notes import Essay, Notes
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary

PROMPT = "interpretation"
EFFORT = "medium"


class Interpreter:
    """The sessions that each think one subject through and write its essay.

    A session's message holds the subject, where to look, the thread index and the earlier essay
    of that name whole, with what the owner wrote into it. `written` names the essays saved, in
    the order their sessions ended.

    Args:
        sessions: Opens the sessions.
        prompts: The prompt library, read at construction.
        notes: The threads and essays.
        owner: The owner's name.
    """

    def __init__(
        self,
        sessions: ReadingSessions,
        prompts: PromptLibrary,
        notes: Notes,
        owner: OwnerName,
    ):
        self._sessions = sessions
        self._prompt = prompts.file(PROMPT)
        self._notes = notes
        self._owner = owner
        self.written: list[str] = []

    async def interpret(self, subject: Subject):
        """Runs the session of `subject`, which saves the essay of that name.

        An essay saved counts as written however the session ends.

        Raises:
            UsagePausedError: When Claude usage is spent.
            TimeoutError: When the session runs too long.
            RuntimeError: When the session ends in an error result or without a save.
        """
        tools = EssayTools(self._notes.essays.draft(subject.name))
        earlier = self._notes.essays.find(subject.name)
        sections = [
            f"# The subject\n{subject.name}: {subject.subject}",
            f"# Where to look\n{subject.where_to_look}",
            f"# The threads\n{self._notes.index().strip() or 'none'}",
            *([] if earlier is None else self._earlier(earlier)),
        ]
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
                self.written.append(subject.name)
        if not tools.saved:
            raise RuntimeError("The session ended with no essay saved")

    def _earlier(self, essay: Essay) -> list[str]:
        sections = [
            f"# The earlier essay, written {essay.written:%Y-%m-%d %H:%M}, in {essay.folder}\n"
            f"{essay.text.strip()}"
        ]
        if essay.his_changes:
            sections.append(
                f"# What {self._owner.label} wrote into it\n"
                f"[+ added +] and [- removed -], each with its surroundings.\n{essay.his_changes}"
            )
        return sections
