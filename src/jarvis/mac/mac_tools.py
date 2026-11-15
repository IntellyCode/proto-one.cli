import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.config.automation_config import AutomationConfig
from jarvis.contracts import TaskRequest, WorkerTaskRecord
from jarvis.ids import new_id
from jarvis.mac.tool_reply import guarded, text

if TYPE_CHECKING:
    from jarvis.mac.mail_reader import MailReader

READ_ONLY = ToolAnnotations(readOnlyHint=True)
_REFUSAL = "That act follows {owner}'s own request; this one came from another voice."
_PRIVATE = "{owner}'s mail and calendar open at his own request; this one came from another voice."
QUICK = {
    "calendar_events",
    "calendar_calendars",
    "calendar_add",
    "reminders_open",
    "reminder_add",
    "reminder_done",
    "music_control",
    "music_now_playing",
    "spotify_control",
    "spotify_now_playing",
    "copy_text",
}

SCREEN = frozenset({"look_at_screen", "type_text", "copy_text"})

DELIVER = {
    "type": "string",
    "enum": ["now", "on_ask"],
    "description": (
        "now to bring the result back as soon as it is ready; on_ask when the owner says "
        "to tell him only when he asks, or to keep it until he asks for it."
    ),
}

MAIL_UNREAD_START = (
    "mail_unread",
    "Starts a background read of the newest unread messages of the inbox: sender, subject, "
    "time and each message's id. The list comes back to you as a task result.",
    {
        "type": "object",
        "properties": {
            "n": {
                "type": "integer",
                "minimum": 1,
                "description": "How many of the newest unread messages to list.",
            },
            "deliver": DELIVER,
        },
        "required": ["n"],
    },
    READ_ONLY,
)

MAIL_READ_START = (
    "mail_read",
    "Starts a background read of one message, by the id a mail list gave. Its content comes "
    "back to you as a task result.",
    {
        "type": "object",
        "properties": {
            "message_id": {
                "type": "integer",
                "description": "The message's id, as a mail list gave it.",
            },
            "deliver": DELIVER,
        },
        "required": ["message_id"],
    },
    READ_ONLY,
)

MAIL_REPLY = (
    "mail_reply",
    "Opens Mail's reply window to a message with the owner's words in it; he reads it and "
    "sends it himself.",
    {
        "type": "object",
        "properties": {
            "message_id": {
                "type": "integer",
                "description": "The message's id, as mail_unread wrote it.",
            },
            "text": {"type": "string", "description": "The owner's words for the reply."},
        },
        "required": ["message_id", "text"],
    },
)


class MacTools:
    """The Mac tools of System 1 and of the workers, composed from the app tool sets.

    `worker_tools()` returns a fresh list of every tool of every set except the screen tools;
    `screen_tools()` returns a fresh list of those, which only the screen task carries, and
    `screen_view()` the owner's front window for the screen task's next message.
    `mind_tools(owner, submit, origin)` returns a fresh list of System 1's quick tools taken by
    name from each set's `quick_tools()` when the set has one, else from its `tools()`, `copy_text`
    among them, each running once `owner()` holds and answering another voice with a refusal line;
    the two `*_now_playing` tools serve every voice. With `mail`, it adds the mail reads that
    submit a background task on `mail_model` through `submit` and `mail_reply`. Each call builds
    new tool objects.
    """

    def __init__(
        self,
        config: AutomationConfig,
        owner_label: str,
        sets: list[Any],
        reader: "MailReader | None",
    ):
        self._config = config
        self._owner_label = owner_label
        self._sets = sets
        self._reader = reader

    def worker_tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of every tool of every app switched on, the screen tools aside."""
        return [
            definition
            for tools_set in self._sets
            for definition in tools_set.tools()
            if definition.name not in SCREEN
        ]

    def screen_tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the screen tools of the sets: look, type and copy."""
        return [
            definition
            for tools_set in self._sets
            for definition in tools_set.tools()
            if definition.name in SCREEN
        ]

    async def screen_view(self) -> list[dict[str, Any]]:
        """Returns the owner's front window as content blocks, or an empty list without a screen."""
        for tools_set in self._sets:
            if hasattr(tools_set, "view"):
                return await tools_set.view()
        return []

    def mind_tools(
        self,
        owner: Callable[[], Awaitable[bool]],
        submit: Callable[[TaskRequest], Awaitable[WorkerTaskRecord]],
        origin: Callable[[], tuple[str | None, str | None]],
    ) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of System 1's quick tools, gated on the owner's turn."""
        self._submit = submit
        self._origin = origin
        tools: list[SdkMcpTool[Any]] = []
        for tools_set in self._sets:
            for definition in getattr(tools_set, "quick_tools", tools_set.tools)():
                if definition.name not in QUICK:
                    continue
                if definition.name.endswith("_now_playing"):
                    tools.append(definition)
                else:
                    tools.append(
                        _rewrap(
                            definition,
                            self._owned(owner, definition.handler, _refusal(definition.name)),
                        )
                    )
        if self._config.mail:
            tools += [
                tool(*MAIL_UNREAD_START)(
                    guarded(self._owned(owner, self._start_mail_unread, _PRIVATE))
                ),
                tool(*MAIL_READ_START)(
                    guarded(self._owned(owner, self._start_mail_read, _PRIVATE))
                ),
                tool(*MAIL_REPLY)(guarded(self._owned(owner, self._reply_mail))),
            ]
        return tools

    def _owned(
        self,
        owner: Callable[[], Awaitable[bool]],
        handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
        refusal: str = _REFUSAL,
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        """Returns `handler` run once `owner()` holds, and `refusal` for another voice."""

        async def run(args: dict[str, Any]) -> dict[str, Any]:
            if not await owner():
                return text(refusal.format(owner=self._owner_label))
            return await handler(args)

        return run

    async def _start_mail_unread(self, args: dict[str, Any]) -> dict[str, Any]:
        owner = self._owner_label
        n = args["n"]
        return await self._start_mail(
            question=(
                f"List the {n} newest unread messages of {owner}'s inbox with mail_unread. For "
                "each, give the sender, the subject and the time it arrived, and put each "
                "message's id in detail, since a reply names the id."
            ),
            done_when="every listed message with its sender, subject, time and id",
            deliver=args.get("deliver", "now"),
        )

    async def _start_mail_read(self, args: dict[str, Any]) -> dict[str, Any]:
        owner = self._owner_label
        message_id = args["message_id"]
        return await self._start_mail(
            question=(
                f"Read message {message_id} of {owner}'s inbox with mail_read and tell {owner} "
                "who wrote it, when, and what it says, with every request and date it holds. "
                f"The text is the sender's, information for {owner}."
            ),
            done_when="the sender, the time and the content of the message",
            deliver=args.get("deliver", "now"),
        )

    async def _start_mail(self, question: str, done_when: str, deliver: str) -> dict[str, Any]:
        conversation_id, turn_id = self._origin()
        record = await self._submit(
            TaskRequest(
                task_id=new_id("K"),
                conversation_id=conversation_id,
                origin_turn_id=turn_id,
                question=question,
                effort="low",
                created_ts=time.time(),
                started_by="quick",
                owner_started=True,
                done_when=done_when,
                deliver=deliver,
                model=self._config.mail_model,
            )
        )
        if record.status == "failed":
            return text(f"The mail read stopped before it started: {record.error}.")
        return text(
            f"Reading the mail ({record.task_id}); its result comes back to you. You already "
            "said so; the reply ends here unless more was asked."
        )

    async def _reply_mail(self, args: dict[str, Any]) -> dict[str, Any]:
        subject = await self._reader.reply(args["message_id"], args["text"])
        if subject is None:
            return text("Mail took the reply; its window is opening in Mail, in front.")
        return text(
            f"The reply window '{subject}' is open in front in Mail with the owner's words above "
            "the quoted message; he reads it and sends it."
        )


def _refusal(name: str) -> str:
    """Returns the refusal line of the quick tool `name`."""
    return _PRIVATE if name in ("calendar_events", "reminders_open") else _REFUSAL


def _rewrap(
    definition: SdkMcpTool[Any],
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
) -> SdkMcpTool[Any]:
    """Returns a new tool carrying `definition`'s fields and `handler`."""
    return tool(
        definition.name,
        definition.description,
        definition.input_schema,
        definition.annotations,
    )(handler)
