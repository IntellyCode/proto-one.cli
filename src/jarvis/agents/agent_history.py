import asyncio
from typing import Any

from claude_agent_sdk import get_session_messages

from jarvis.agents.agent_folders import AgentFolders
from jarvis.contracts import AgentEntry, AgentSender
from jarvis.personality.owner_name import OwnerName

BEGIN = "Begin the task in your brief."
INTERRUPT = "[Request interrupted by user"


class AgentHistory:
    """The messages an agent receives and the entries rebuilt from its session transcript.

    `tagged` puts the sender's label in front of a message, `[<owner>] <text>` or
    `[<assistant>] <text>`, with the assistant's configured name. `entries` reads the main
    thread of a persisted session from its jsonl file in the working folder `AgentFolders` names
    and returns its text, tool calls, tool results, messages and interruption markers as
    entries; a message's sender is read from its tag, and the opening message that starts the
    task is left out.
    """

    def __init__(self, owner: OwnerName, assistant: str, folders: AgentFolders):
        self._owner = owner
        self._assistant = assistant
        self._folders = folders

    def tagged(self, sender: AgentSender, text: str) -> str:
        """Returns `text` led by the tag of `sender`."""
        return f"[{self._label(sender)}] {text}"

    async def entries(self, session_id: str, ts: float) -> list[AgentEntry]:
        """Returns the entries of session `session_id`, each stamped `ts`."""
        messages = await asyncio.to_thread(
            get_session_messages, session_id, str(self._folders.of(session_id))
        )
        entries: list[AgentEntry] = []
        tools: dict[str, str] = {}
        for message in messages:
            content = message.message.get("content", "")
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            for block in blocks:
                entry = self._entry(message.type, block, tools, ts)
                if entry is not None:
                    entries.append(entry)
        return entries

    def _entry(
        self, role: str, block: dict[str, Any], tools: dict[str, str], ts: float
    ) -> AgentEntry | None:
        match role, block.get("type"):
            case "assistant", "text":
                return AgentEntry(ts=ts, kind="text", text=block["text"])
            case "assistant", "tool_use":
                tools[block["id"]] = block["name"]
                return AgentEntry(
                    ts=ts,
                    kind="tool_call",
                    tool=block["name"],
                    arguments=block.get("input", {}),
                    call_id=block["id"],
                )
            case "user", "tool_result":
                return AgentEntry(
                    ts=ts,
                    kind="tool_result",
                    text=_result_text(block.get("content")),
                    tool=tools.get(block["tool_use_id"]),
                    call_id=block["tool_use_id"],
                    is_error=bool(block.get("is_error")),
                )
            case "user", "text" if block["text"].startswith(INTERRUPT):
                return AgentEntry(ts=ts, kind="interrupted")
            case "user", "text" if block["text"] != BEGIN:
                sender, text = self._split(block["text"])
                return AgentEntry(ts=ts, kind="message", text=text, sender=sender)
        return None

    def _split(self, text: str) -> tuple[AgentSender | None, str]:
        for sender in ("jarvis", "owner"):
            tag = f"[{self._label(sender)}] "
            if text.startswith(tag):
                return sender, text[len(tag) :]
        return None, text

    def _label(self, sender: AgentSender) -> str:
        return self._assistant if sender == "jarvis" else self._owner.label


def _result_text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(part.get("text", "") for part in content)
    return content or ""
