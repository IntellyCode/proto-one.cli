from collections.abc import Sequence
from pathlib import Path

from jarvis.sdk.folder_policy_hook import FolderPolicyHook


class ReadCheck:
    """Answers whether a session may read or write a path, by the rules of its `FolderPolicyHook`.

    The hook holds the session's read roots, `write_roots` and deny list; `reason` asks it about
    a `Read` and `write_reason` about a `Write`, so a tool's answer is the file tools' answer.
    """

    def __init__(
        self,
        read_roots: list[Path],
        deny: list[str],
        cwd: Path,
        write_roots: Sequence[Path] = (),
    ):
        self._hook = FolderPolicyHook(read_roots, list(write_roots), deny)
        self._cwd = cwd

    async def reason(self, path: str) -> str | None:
        """Returns None when `path` is readable, else the reason the policy gives."""
        return await self._ask("Read", path)

    async def write_reason(self, path: str) -> str | None:
        """Returns None when `path` is writable, else the reason the policy gives."""
        return await self._ask("Write", path)

    async def _ask(self, tool_name: str, path: str) -> str | None:
        decision = await self._hook(
            {"tool_name": tool_name, "tool_input": {"file_path": path}, "cwd": str(self._cwd)},
            None,
            None,
        )
        if not decision:
            return None
        return decision["hookSpecificOutput"]["permissionDecisionReason"]
