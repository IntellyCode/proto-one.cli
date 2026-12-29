from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.memory.turn_log import TurnLog
from jarvis.tools import Act, Tool
from jarvis.tools.reply import text

OFF_RECORD_SCHEMA = {
    "type": "object",
    "properties": {
        "on": {
            "type": "boolean",
            "description": "True to go off the record, false to go back on.",
        },
        "earlier": {
            "type": "boolean",
            "description": (
                "True to take the owner's turn before this one and your reply to it off the "
                "record too, when he asks you to forget what he just said."
            ),
        },
    },
    "required": ["on"],
}


class RecordTools:
    """The tool `off_record`, which takes the owner's conversation off the record.

    `origin` returns the conversation id and the turn id System 1 answers. With `on` true the tool
    marks the asking turn and opens the turn log's off-the-record span on the conversation: every
    later turn of it, the owner's and System 1's, is stored off the record, and memory leaves
    those turns out. With `earlier` true the two turns before the asking turn of that
    conversation, the owner's remark and System 1's reply, join them. `on` false ends the span.
    A new conversation starts on the record.
    """

    def __init__(self, turns: TurnLog, origin: Callable[[], tuple[str | None, str | None]]) -> None:
        self._turns = turns
        self._origin = origin

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding `off_record`."""
        return [
            Tool(
                "off_record",
                "Takes this conversation off the record, or back on it. Off the record, what is "
                "said stays in this conversation and out of your memory, until the owner asks to "
                "go back on or the conversation ends.",
                OFF_RECORD_SCHEMA,
                Act.LOOK,
                self._off_record,
            )
        ]

    async def _off_record(self, args: dict[str, Any]) -> dict[str, Any]:
        conversation_id, turn_id = self._origin()
        if args["on"] == await self._turns.off_record_in(conversation_id):
            return text("Already off the record." if args["on"] else "Already on the record.")
        if not args["on"]:
            await self._turns.end_off_record(conversation_id)
            logger.debug("Off the record: on=False")
            return text("Back on the record.")
        await self._turns.begin_off_record(conversation_id)
        logger.debug("Off the record: on=True")
        asking = None if turn_id is None else await self._turns.get(turn_id)
        if asking is not None:
            await self._turns.set_off_record(asking.turn_id)
        if args.get("earlier") and asking is not None:
            for record in await self._turns.recent(2, before_ts=asking.t_start):
                if record.conversation_id == conversation_id:
                    await self._turns.set_off_record(record.turn_id)
            return text(
                "Off the record, with the turn before this one, until the owner asks to go back "
                "on or this conversation ends."
            )
        return text("Off the record until the owner asks to go back on or this conversation ends.")
