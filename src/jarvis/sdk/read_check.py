from pathlib import Path

from jarvis.sdk.folder_policy_hook import FolderPolicyHook


class ReadCheck:
    """Answers whether a session may read a path, by the read rules of its `FolderPolicyHook`."""

    def __init__(self, read_roots: list[Path], deny: list[str], cwd: Path):
        self._hook = FolderPolicyHook(read_roots, [], deny)
        self._cwd = cwd

    async def reason(self, path: str) -> str | None:
        """Returns None when `path` is readable, else the reason the policy gives."""
        decision = await self._hook(
            {"tool_name": "Read", "tool_input": {"file_path": path}, "cwd": str(self._cwd)},
            None,
            None,
        )
        if not decision:
            return None
        return decision["hookSpecificOutput"]["permissionDecisionReason"]
