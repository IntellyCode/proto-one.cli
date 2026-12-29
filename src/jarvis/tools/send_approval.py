import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger

from jarvis.tools.reply import text

CODE_TTL_S = 600.0
CONFIRM = {
    "type": "string",
    "description": "The one-time code a first call without it returned with the preview. Call "
    "the tool again with the same arguments and this code after the owner has said yes to "
    "the preview.",
}
STAGED = (
    "Staged; nothing is sent yet.\n{preview}\nCode: {code}, valid {minutes} minutes, one use. "
    "Show the owner this preview and wait for his yes; then call {tool} again with the same "
    'arguments and confirm="{code}".'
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
    and a one-time code bound to `tool`, that preview and every other argument, valid for
    `ttl_s` seconds. A call with a code that matches all three runs `run()` once and answers its
    outcome; an unknown, used, expired or mismatched code answers a refusal and the code is
    spent. Staged codes live in memory.
    """

    def __init__(self, ttl_s: float = CODE_TTL_S, clock: Callable[[], float] = time.monotonic):
        self._ttl_s = ttl_s
        self._clock = clock
        self._staged: dict[str, tuple[tuple[str, str, dict[str, Any]], float]] = {}

    async def send(
        self,
        tool: str,
        args: dict[str, Any],
        preview: str,
        run: Callable[[], Awaitable[str]],
        changed: str | None = None,
    ) -> dict[str, Any]:
        """Stages the send, or runs it when `args["confirm"]` holds the matching code.

        Args:
            tool: The tool's name.
            args: The call's arguments, all that shape the send, with `confirm`.
            preview: What the owner says yes to.
            run: Sends, and returns the reply.
            changed: The answer to a code of another call or preview, the generic refusal when
                None.
        """
        code = args.get("confirm")
        call = (tool, preview, {key: value for key, value in args.items() if key != "confirm"})
        if not code:
            return text(self._stage(call))
        staged = self._staged.pop(code, None)
        if staged is None:
            logger.debug("Send code unknown: tool={} code={}", tool, code)
            return text(UNKNOWN.format(code=code, tool=tool))
        staged_call, expires = staged
        if self._clock() > expires:
            logger.debug("Send code expired: tool={} code={}", tool, code)
            return text(EXPIRED.format(code=code, tool=tool))
        if staged_call != call:
            logger.debug("Send code mismatched: tool={} code={}", tool, code)
            return text(changed or CHANGED.format(code=code, tool=tool))
        logger.info("Send {} released by its code", tool)
        return text(await run())

    def _stage(self, call: tuple[str, str, dict[str, Any]]) -> str:
        tool, preview, _ = call
        now = self._clock()
        self._staged = {k: v for k, v in self._staged.items() if v[1] >= now}
        code = secrets.token_hex(3)
        self._staged[code] = (call, now + self._ttl_s)
        logger.debug("Send staged: tool={} code={} ttl_s={:g}", tool, code, self._ttl_s)
        return STAGED.format(preview=preview, code=code, minutes=round(self._ttl_s / 60), tool=tool)
