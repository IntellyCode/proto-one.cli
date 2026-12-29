from collections.abc import Callable
from pathlib import Path

from jarvis.brain.thread_tools import ThreadTools
from jarvis.config import JarvisConfig
from jarvis.config.paths_config import PROJECT
from jarvis.contracts.literals import Effort
from jarvis.interpretation.reading_tools import ReadingTools
from jarvis.notes import Notes
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.tools import Access, Tool, Toolset
from jarvis.transcript.conversation_reader import ConversationReader

ROLE = "interpretation"
SESSION_TIMEOUT_S = 3600.0
"""The longest one session runs, in seconds; assumed, to be set from measured runs."""
CLOSED_LOGS = "**/debug*.log"
"""The debug logs, which hold speech taken off the record."""


class ReadingSessions:
    """Opens the sessions of a run, the finder's and each interpreter's, which read and hand in.

    Every session is one question of the `interpretation` role. It holds `read_conversation`,
    `search_conversations`, `recall_thread`, `Read`, `Glob`, `Grep` and the tools of its caller.
    Its file tools read Jarvis's source, docs, config and logs and write nothing. Its message
    starts with today's date, where the files lie and the owner's memory file.

    Args:
        config: The configuration.
        gateway: The Claude gateway.
        reader: The conversation record by time, which the reading tools read.
        notes: The memory file, the threads and the essays.
        owner: The owner's name.
        time: The time sense, which names the local times.
        now: The clock, in epoch seconds.
    """

    def __init__(
        self,
        config: JarvisConfig,
        gateway: ClaudeGateway,
        reader: ConversationReader,
        notes: Notes,
        owner: OwnerName,
        time: TimeSense,
        now: Callable[[], float],
    ):
        paths = config.paths
        logs = paths.data_dir / "logs"
        self._cwd = PROJECT / "src"
        self._access = Access(
            [self._cwd, PROJECT / "docs", paths.config_dir, logs],
            [],
            [*config.access.deny_read, CLOSED_LOGS],
            data_dir=paths.data_dir,
            open_folder=logs,
            cwd=self._cwd,
        )
        self._settings_dir = paths.data_dir / "run" / "interpretation"
        self._budget_usd = config.experimental.interpretation.budget_usd
        self._tool_timeout_s = config.claude.tool_timeout_s
        self._gateway = gateway
        self._notes = notes
        self._owner = owner
        self._time = time
        self._now = now
        self._reading = [
            *ReadingTools(reader, owner.label, config.listen.name).tools,
            *ThreadTools(notes, essays=True).tools,
        ]

    async def ask(
        self,
        system_prompt: Path,
        sections: list[str],
        tools: list[Tool],
        *,
        effort: Effort,
        job_id: str,
    ):
        """Runs one session to its end.

        Args:
            system_prompt: The absolute path of the rendered system prompt.
            sections: The sections of the message that follow the date and the memory file.
            tools: The tools the session holds beside the reading tools.
            effort: The effort level.
            job_id: The job the session is metered under, unique among the sessions open at once.

        Raises:
            UsagePausedError: When Claude usage is spent.
            TimeoutError: When the session runs past `SESSION_TIMEOUT_S` seconds.
            RuntimeError: When the session ends in an error result, such as its budget cap.
        """
        message = "\n\n".join(
            [
                f"# Today\n{self._time.local(self._now()):%A %Y-%m-%d %H:%M}",
                self._files(),
                f"# {self._owner.label}'s memory file\n{self._notes.standing().strip() or 'empty'}",
                *sections,
            ]
        )
        _, result = await self._gateway.ask_once(
            ROLE,
            message,
            system_prompt,
            self._cwd,
            self._budget_usd,
            effort=effort,
            job_id=job_id,
            toolset=Toolset([*self._reading, *tools], self._tool_timeout_s),
            access=self._access,
            settings_dir=self._settings_dir,
            timeout_s=SESSION_TIMEOUT_S,
        )
        if result.is_error:
            raise RuntimeError(f"The session ended in an error: {result.subtype}")

    def _files(self) -> str:
        """Returns the section that says where the source, the documents and each log lie.

        The logs stand one by one, since `Grep` passes over a folder that git ignores.
        """
        source, docs, config, logs = self._access.read
        files = sorted(logs.glob("jarvis*.log"), key=lambda path: path.stat().st_mtime)
        lines = [f"- source: {source}", f"- documents: {docs}", f"- settings and prompts: {config}"]
        lines += [f"- log: {path}" for path in files]
        return "# Files to read and search, a log by its own path\n" + "\n".join(lines)
