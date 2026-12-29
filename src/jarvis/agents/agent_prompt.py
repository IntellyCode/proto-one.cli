from pathlib import Path

from jarvis.contracts import AgentRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from jarvis.skills.skills import Skills


class AgentPrompt:
    """The system prompt of an agent, written to `<run_dir>/<short id>.md`.

    The text is `agent.md` rendered with the owner label, the sections of `standing` (the
    defaults and the memory file), the owner's skills listing, the agent's write folders under
    `## Where you write` (one line stating that there are none when `write_roots` is empty), and
    the agent's brief under `## Your brief`.
    """

    def __init__(
        self,
        prompts: PromptLibrary,
        skills: Skills,
        standing: StandingSections,
        run_dir: Path,
        write_roots: list[Path],
    ):
        self._prompts = prompts
        self._skills = skills
        self._standing = standing
        self._run_dir = run_dir
        self._write_roots = write_roots

    def file(self, record: AgentRecord) -> Path:
        """Writes the prompt of `record` and returns the absolute path of the file."""
        parts = [self._prompts.text("agent").strip()]
        if (standing := self._standing.text()) is not None:
            parts.append(standing)
        if (skills := self._skills.listing()) is not None:
            parts.append(skills)
        parts.append(self._writing())
        parts.append(f"## Your brief\n\n{record.task}")
        self._run_dir.mkdir(parents=True, exist_ok=True)
        path = (self._run_dir / f"{record.short_id}.md").absolute()
        path.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
        return path

    def _writing(self) -> str:
        if not self._write_roots:
            return "## Where you write\n\nYour session has no write folders."
        folders = "\n".join(f"- {root}" for root in self._write_roots)
        return f"## Where you write\n\nYour session writes files inside these folders:\n{folders}"
