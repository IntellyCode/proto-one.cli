import os
import subprocess


class TmuxClient:
    """Lists the pids of the tmux clients.

    A call returns an empty list while the environment variable `TMUX` is unset, and every
    client's pid while it is set.
    """

    def __call__(self) -> list[int]:
        """Returns the pid of every tmux client, or an empty list outside tmux."""
        if not os.environ.get("TMUX"):
            return []
        result = subprocess.run(
            ["tmux", "list-clients", "-F", "#{client_pid}"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=True,
        )
        return [int(pid) for pid in result.stdout.split()]
