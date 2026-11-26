from collections.abc import Callable
from pathlib import Path

from jarvis.contracts import AgentRecord
from jarvis.memory.memory_folder import FACTS, RECENT
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.skills.skills import Skills


class AgentPrompt:
    """The system prompt of an agent, written to `<run_dir>/<short id>.md`.

    The text is `agent.md` rendered with the owner label, the Facts and Standing preferences
    sections of the memory file `memory()` returns, the owner's skills listing, and the agent's
    brief under `## Your brief`.
    """

    def __init__(
        self,
        prompts: PromptLibrary,
        skills: Skills,
        memory: Callable[[], str],
        run_dir: Path,
    ):
        self._prompts = prompts
        self._skills = skills
        self._memory = memory
        self._run_dir = run_dir

    def file(self, record: AgentRecord) -> Path:
        """Writes the prompt of `record` and returns the absolute path of the file."""
        parts = [self._prompts.text("agent").strip()]
        memory = self._memory()
        start = memory.find(FACTS)
        if start >= 0:
            end = memory.find(f"\n{RECENT}", start)
            parts.append(memory[start : None if end < 0 else end].strip())
        if (skills := self._skills.listing()) is not None:
            parts.append(skills)
        parts.append(f"## Your brief\n\n{record.task}")
        self._run_dir.mkdir(parents=True, exist_ok=True)
        path = (self._run_dir / f"{record.short_id}.md").absolute()
        path.write_text("\n\n".join(parts) + "\n")
        return path
