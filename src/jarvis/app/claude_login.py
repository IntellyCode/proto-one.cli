import json
import os
import subprocess
from pathlib import Path


class ClaudeLogin:
    """Reads the login state of the Claude Code CLI bundled with the Agent SDK."""

    def is_logged_in(self, config_dir: Path | None) -> bool:
        """Returns whether `claude auth status` reports a login, for the CLI's own account.

        The login directory is `config_dir` when given, else the environment's. The command reads
        local state and sends no query.
        """
        import claude_agent_sdk

        cli = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
        env = os.environ | ({"CLAUDE_CONFIG_DIR": str(config_dir)} if config_dir else {})
        try:
            done = subprocess.run(
                [str(cli), "auth", "status"], capture_output=True, text=True, timeout=30, env=env
            )
            return bool(json.loads(done.stdout)["loggedIn"])
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
            return False
