import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.osa_error import OsaError
from jarvis.mac.tool_reply import guarded, text


def test_text_wraps_the_reply_in_the_mcp_content_list():
    assert text("Added.") == {"content": [{"type": "text", "text": "Added."}]}


@pytest.mark.parametrize(
    "error",
    [
        AccessError("Automation of Mail for Terminal is off."),
        ValueError("No list is named Errands."),
        OsaError("Mail did not answer."),
        TimeoutError("Mail took too long."),
        RuntimeError("The store refused the save."),
    ],
)
async def test_guarded_answers_an_error_as_text(error):
    async def handler(args):
        raise error

    assert await guarded(handler)({}) == text(str(error))
