"""The Mail tool classes over the scripted Mac, and the call of one tool."""

from datetime import datetime
from typing import Any

from jarvis.mac.mail.mail_header import MailHeader
from jarvis.tools import Tool
from tests.fakes.served import served

A_MOMENT = datetime(2026, 11, 14, 9, 30).timestamp()


def listed(message_id: int = 7, **given: Any) -> dict:
    """Returns one message as a listing script answers it."""
    return {
        "id": message_id,
        "from": "Maya <maya@example.com>",
        "subject": "Quarterly plan",
        "date": datetime.fromtimestamp(A_MOMENT).astimezone().isoformat(),
        "read": False,
        "flagged": False,
        **given,
    }


def header(message_id: int = 7) -> MailHeader:
    """Returns the header of `listed(message_id)`."""
    return MailHeader.parse(listed(message_id), "", "inbox")


async def call(tools: list[Tool], name: str, args: dict[str, Any]) -> str:
    """Calls the tool `name` as the server does and returns its reply's text."""
    tool = next(tool for tool in served(tools) if tool.name == name)
    result = await tool.handler(args)
    return result["content"][0]["text"]
