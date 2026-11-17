import pytest
from loguru import logger

from jarvis.mac.mail_log import logged


async def test_a_failed_action_logs_its_submission_and_its_failure_then_raises():
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")

    async def run() -> str:
        raise ValueError("Mail refused")

    try:
        with pytest.raises(ValueError, match="Mail refused"):
            await logged("send", "to ann@example.com, subject «Plan»", run)
    finally:
        logger.remove(sink)
    assert [line.strip() for line in lines] == [
        "Mail send submitted: to ann@example.com, subject «Plan»",
        "Mail send outcome: failed, ValueError: Mail refused",
    ]
