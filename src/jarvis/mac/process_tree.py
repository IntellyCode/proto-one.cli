from collections.abc import Callable


class ProcessTree:
    """Lists a process and its ancestors.

    `parent` returns the parent pid of a pid. `client` returns the pids of the tmux clients
    attached to the assistant's server, or an empty list outside tmux. `lineage` returns the pid
    followed by each ancestor, nearest first, ending before pid 1, and then, for each client, the
    client pid followed by each of its ancestors that the chains so far lack.
    """

    def __init__(
        self,
        parent: Callable[[int], int],
        client: Callable[[], list[int]] = lambda: [],
    ):
        self._parent = parent
        self._client = client

    def lineage(self, pid: int) -> list[int]:
        """Returns `pid`, its ancestors and the chain of every tmux client."""
        pids = self._chain(pid)
        for client in self._client():
            if client > 1:
                pids += [other for other in self._chain(client) if other not in pids]
        return pids

    def _chain(self, pid: int) -> list[int]:
        chain: list[int] = []
        while pid > 1 and pid not in chain:
            chain.append(pid)
            pid = self._parent(pid)
        return chain
