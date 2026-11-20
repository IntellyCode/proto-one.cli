from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflection.calibration import Calibration

if TYPE_CHECKING:
    from jarvis.skills.skills import Skills


class ReflectionPrompt:
    """Writes the system-prompt file of a reflection session.

    The file holds, in order: the constitution, `reflect.md` with the common and reflection parts
    of the paradigm, the `## My skills` menu of `skills`, the `blocks` (the `[Core]` lines of the
    learned principles), the parts of `Calibration` (the owner's principles for System 2 and
    the calibration block), and, for a session that continues a conversation,
    "## This conversation so far" with the summary and the carried lines word for word.
    Files go to `<run_dir>/reflect/`.
    """

    def __init__(
        self,
        prompts: PromptLibrary,
        constitution: Callable[[], str],
        blocks: Callable[[], Awaitable[list[str]]],
        calibration: Calibration,
        run_dir: Path,
        skills: "Skills | None" = None,
    ):
        self._skills = skills
        self._prompts = prompts
        self._constitution = constitution
        self._blocks = blocks
        self._calibration = calibration
        self.directory = run_dir / "reflect"

    async def write(self, job_id: str, summary: str | None, carried: list[str]) -> Path:
        """Writes the prompt of session `job_id` and returns its absolute path."""
        parts = [
            self._constitution(),
            self._prompts.text("reflect").strip(),
            *([] if self._skills is None else [self._skills.menu()]),
            *await self._blocks(),
            *await self._calibration.blocks(),
        ]
        text = "\n\n".join(parts) + "\n"
        if summary is not None or carried:
            lines = [
                "## This conversation so far",
                "You are in the middle of a conversation; the next message continues it.",
            ]
            if summary is not None:
                lines += ["Earlier, in summary:", summary]
            if carried:
                lines += ["Most recently, word for word:", *carried]
            text += "\n" + "\n".join(lines) + "\n"
        self.directory.mkdir(parents=True, exist_ok=True)
        path = (self.directory / f"{job_id}.md").absolute()
        path.write_text(text)
        return path
