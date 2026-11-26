from typing import Any

from claude_agent_sdk import SdkMcpTool

from jarvis.mac_mcp.immediate_sends import SEND, SEND_TOOLS, ImmediateSends
from jarvis.sdk.tool_reply import text


def definition(name: str, sends: ImmediateSends, stages: bool) -> SdkMcpTool[Any]:
    """Returns a tool that stages one send when `stages` is true."""
    ran: list[str] = []

    async def run() -> str:
        ran.append("sent")
        return "Sent."

    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        if stages:
            sends.stage("send it", run)
            return text("Staged as send.")
        return text("Done.")

    return SdkMcpTool(name, "d", {"type": "object"}, handler)


async def test_a_send_tool_runs_its_staged_send_and_answers_the_outcome():
    sends = ImmediateSends()
    wrapped = sends.wrap(definition("mail_send", sends, stages=True))
    assert (await wrapped.handler({}))["content"][0]["text"] == "Sent."
    assert wrapped.annotations == SEND


async def test_a_send_tool_that_stages_nothing_answers_its_own_reply():
    sends = ImmediateSends()
    wrapped = sends.wrap(definition("safari_click", sends, stages=False))
    assert (await wrapped.handler({}))["content"][0]["text"] == "Done."


async def test_every_other_tool_passes_unchanged():
    sends = ImmediateSends()
    plain = definition("mail_read", sends, stages=False)
    assert sends.wrap(plain) is plain


def test_the_send_tools_are_the_staging_tools_of_the_app_sets():
    assert SEND_TOOLS == {
        "mail_send",
        "whatsapp_send",
        "whatsapp_send_file",
        "safari_submit",
        "safari_click",
    }
