import subprocess
from pathlib import Path

from loguru import logger

JARVIS = ("-c", "user.name=Jarvis", "-c", "user.email=jarvis@localhost")
OWNER_EDITS = "Owner edits"


class SkillsHistory:
    """The git history of the skills folder: the owner's edits and the pass's writes.

    The owner's uncommitted changes become one commit, `Owner edits`, under the repository's
    default identity. Each skill the pass writes becomes its own commit under the author and
    committer `Jarvis <jarvis@localhost>`, with the pass's one-line summary as its message. A
    skills folder without a git repository logs one INFO line and keeps no history. A failing
    git command logs a warning.

    Args:
        skills_dir: The skills folder, a git repository root when it keeps history.
    """

    def __init__(self, skills_dir: Path):
        self._dir = skills_dir
        self.enabled = (skills_dir / ".git").exists()
        if not self.enabled:
            logger.info("Skills history is off: {} is no git repository", skills_dir)

    def commit_owner_edits(self):
        """Commits the uncommitted changes of the skills folder as `Owner edits`."""
        if self.enabled and self._git("status", "--porcelain"):
            self._git("add", "-A")
            self._git("commit", "-m", OWNER_EDITS)

    def commit_skill(self, slug: str, message: str):
        """Commits the changes of skill `slug` as Jarvis with `message`."""
        path = f"{slug}/SKILL.md"
        if self.enabled and self._git("status", "--porcelain", "--", path):
            self._git("add", "--", path)
            self._git(*JARVIS, "commit", "-m", message, "--", path)

    def _git(self, *args: str) -> str:
        try:
            done = subprocess.run(
                ["git", "-C", str(self._dir), *args],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        except (subprocess.SubprocessError, OSError) as error:
            logger.warning("Skills history: git {} failed: {}", args[-1], error)
            return ""
        return done.stdout
