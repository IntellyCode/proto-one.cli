from pathlib import Path

from jarvis.sdk.session_files import SessionFiles


class AgentFolders:
    """The working folders of Jarvis's agents.

    `cwd` is the run folder every new agent session works in, so its Claude Code session files
    sit in that folder's own project. `legacy` is the folder earlier agents worked in. `of`
    returns the working folder of a session: `legacy` when the session's transcript sits only in
    the legacy project folder, `cwd` for every other session.
    """

    def __init__(self, cwd: Path, legacy: Path):
        self.cwd = cwd
        self._legacy = legacy

    def of(self, session_id: str | None) -> Path:
        """Returns the working folder that holds the transcript of `session_id`."""
        if session_id is None or SessionFiles(self.cwd).has(session_id):
            return self.cwd
        return self._legacy if SessionFiles(self._legacy).has(session_id) else self.cwd
