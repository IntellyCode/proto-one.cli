import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import ToolAnnotations
from loguru import logger

from jarvis.sdk.tool_reply import text

CODE_TTL_S = 600.0
SEND_TOOLS = frozenset(
    {
        "mail_send",
        "mail_redirect",
        "whatsapp_send",
        "whatsapp_send_file",
        "safari_submit",
        "safari_click",
    }
)
MARK = ToolAnnotations(destructiveHint=True, openWorldHint=True)
CONFIRM = {
    "type": "string",
    "description": "The one-time code a first call without it returned with the preview. Call "
    "the tool again with the same arguments and this code after the owner has said yes to "
    "the preview.",
}
STAGED = (
    "Staged; nothing is sent yet.\n{preview}\nCode: {code}, valid {minutes} minutes, one use. "
    "Show the owner this preview and wait for his yes; then call {tool} again with the same "
    "arguments and confirm=\"{code}\"."
)
UNKNOWN = "Code {code} is unknown or already used. Call {tool} without a code to stage it again."
EXPIRED = "Code {code} has expired. Call {tool} without a code to stage it again."
CHANGED = (
    "The content differs from what code {code} staged. Call {tool} without a code to stage "
    "it again."
)


class SendApproval:
    """The two-step check of every send tool, shared by Jarvis and the stdio server.

    `send(tool, args, preview, run)` answers a call without `args["confirm"]` with `preview`
    and a one-time code bound to `tool` and exactly that preview, valid for `ttl_s` seconds.
    A call with a code that matches the preview of the same tool runs `run()` once and answers
    its outcome; an unknown, used, expired or mismatched code answers a refusal and the code
    is spent. Staged codes live in memory.
    """

    def __init__(
        self, ttl_s: float = CODE_TTL_S, clock: Callable[[], float] = time.monotonic
    ):
        self._ttl_s = ttl_s
        self._clock = clock
        self._staged: dict[str, tuple[str, str, float]] = {}

    async def send(
        self,
        tool: str,
        args: dict[str, Any],
        preview: str,
        run: Callable[[], Awaitable[str]],
        changed: str | None = None,
    ) -> dict[str, Any]:
        """Stages the send, or runs it when `args["confirm"]` holds the matching code.

        A code whose preview differs answers `changed` when given, else the generic refusal.
        """
        code = args.get("confirm")
        if not code:
            return text(self._stage(tool, preview))
        staged = self._staged.pop(code, None)
        if staged is None:
            logger.debug("Send code unknown: tool={} code={}", tool, code)
            return text(UNKNOWN.format(code=code, tool=tool))
        staged_tool, staged_preview, expires = staged
        if self._clock() > expires:
            logger.debug("Send code expired: tool={} code={}", tool, code)
            return text(EXPIRED.format(code=code, tool=tool))
        if (staged_tool, staged_preview) != (tool, preview):
            logger.debug("Send code mismatched: tool={} code={}", tool, code)
            return text(changed or CHANGED.format(code=code, tool=tool))
        logger.info("Send {} released by its code", tool)
        return text(await run())

    def _stage(self, tool: str, preview: str) -> str:
        now = self._clock()
        self._staged = {k: v for k, v in self._staged.items() if v[2] >= now}
        code = secrets.token_hex(3)
        self._staged[code] = (tool, preview, now + self._ttl_s)
        logger.debug("Send staged: tool={} code={} ttl_s={:g}", tool, code, self._ttl_s)
        return STAGED.format(
            preview=preview, code=code, minutes=round(self._ttl_s / 60), tool=tool
        )
