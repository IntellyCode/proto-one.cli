from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server
from mcp.server.stdio import stdio_server

from jarvis.mac import Mac
from jarvis.mac_mcp.immediate_sends import ImmediateSends
from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig
from jarvis.sdk.read_check import ReadCheck

NAME = "jarvis-mac"
CALLER = "mcp-client"


class MacMcpServer:
    """The Mac tools of Jarvis as a stdio MCP server for any MCP client.

    `tools()` returns the tools of every app `config.automation` switches on, built by `Mac`
    with reads and writes under one `ReadCheck` on the config's folders, and sends running at
    once with the send tools marked by `ImmediateSends`. `serve()` answers the MCP protocol on
    the process's stdin and stdout until the client closes the connection.
    """

    def __init__(self, config: MacMcpConfig):
        zone = None if config.timezone is None else ZoneInfo(config.timezone)
        config.data_dir.mkdir(parents=True, exist_ok=True)
        check = ReadCheck(
            config.read_folders,
            [str(Path(pattern).expanduser()) for pattern in config.deny],
            Path.home(),
            config.write_folders,
        )
        sends = ImmediateSends()

        async def absent() -> str:
            return ""

        def parse(value: str) -> float:
            moment = datetime.fromisoformat(value)
            return (moment if moment.tzinfo else moment.replace(tzinfo=zone)).timestamp()

        mac = Mac(
            config.automation,
            config.owner,
            parse,
            lambda ts: datetime.fromtimestamp(ts, zone),
            sends.stage,
            queue_name="Jarvis queue",
            queue_file=config.data_dir / "music_queue.json",
            absence=absent,
            readable=check.reason,
            writable=check.write_reason,
            task=lambda: CALLER,
        )
        self._tools = [sends.wrap(definition) for definition in mac.tools.tools()]

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns the tools the server lists."""
        return list(self._tools)

    async def serve(self):
        """Serves the tools over stdio until the client disconnects."""
        server = create_sdk_mcp_server(NAME, tools=self._tools)["instance"]
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
