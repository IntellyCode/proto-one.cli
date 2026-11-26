import sys
from pathlib import Path

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from jarvis.mac_mcp import MacMcpServer
from jarvis.mac_mcp.immediate_sends import SEND_TOOLS
from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig

SWITCHES = (
    "  chrome: false\n  calendar: false\n  mail: true\n  music: false\n  spotify: false\n"
    "  safari: true\n  whatsapp: false\n  books: false\n  iwork: false\n  screen: false\n"
    "  terminal: true\n"
)


def config_file(tmp_path: Path) -> Path:
    """Writes a config that serves Mail, Safari and Terminal with its data under `tmp_path`."""
    path = tmp_path / "config.yaml"
    path.write_text(f"data_dir: {tmp_path / 'data'}\nautomation:\n{SWITCHES}")
    return path


def test_the_server_holds_the_tools_of_the_switched_on_apps(tmp_path: Path):
    server = MacMcpServer(MacMcpConfig.load(config_file(tmp_path)))
    names = {definition.name for definition in server.tools()}
    assert {"mail_send", "safari_upload", "terminal_run"} <= names
    assert not any(name.startswith("music_") for name in names)


async def test_the_stdio_server_answers_the_handshake_and_lists_its_tools(tmp_path: Path):
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "jarvis.mac_mcp", "--config", str(config_file(tmp_path))],
    )
    async with Client(parameters) as client:
        listed = (await client.list_tools()).tools
    names = {tool.name for tool in listed}
    assert {"mail_send", "safari_submit", "safari_upload", "terminal_run"} <= names
    marked = {
        tool.name for tool in listed if tool.annotations and tool.annotations.destructive_hint
    }
    assert marked == SEND_TOOLS & names
