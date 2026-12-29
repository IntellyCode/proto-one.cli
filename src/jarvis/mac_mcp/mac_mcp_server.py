from datetime import datetime
from zoneinfo import ZoneInfo

from mcp.server.stdio import stdio_server

from jarvis.mac import Mac
from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig
from jarvis.machine.macos.caret import caret
from jarvis.tools import Access, Toolset

NAME = "jarvis-mac"


class MacMcpServer:
    """The Mac tools of Jarvis as a stdio MCP server for any MCP client.

    `tools()` returns the tools of every app `config.automation` switches on, built by `Mac`
    with reads and writes under one `Access` on the config's folders; the send tools take
    the `confirm` code of `SendApproval` and carry `destructiveHint` and `openWorldHint`.
    `serve()` answers the MCP protocol on the process's stdin and stdout until the client
    closes the connection.
    """

    def __init__(self, config: MacMcpConfig):
        zone = None if config.timezone is None else ZoneInfo(config.timezone)
        config.data_dir.mkdir(parents=True, exist_ok=True)
        access = Access(config.read_folders, config.write_folders, config.deny)

        def parse(value: str) -> float:
            moment = datetime.fromisoformat(value)
            return (moment if moment.tzinfo else moment.replace(tzinfo=zone)).timestamp()

        clipboard, typer = caret()
        mac = Mac(
            config.automation,
            config.owner,
            parse,
            lambda ts: datetime.fromtimestamp(ts, zone),
            queue_name="Jarvis queue",
            queue_file=config.data_dir / "music_queue.json",
            readable=access.read_reason,
            writable=access.write_reason,
            chrome_env={},
            typer=typer,
            clipboard=clipboard,
        )
        self._tools = Toolset(mac.tools.tools(), None)

    def tools(self) -> Toolset:
        """Returns the tools the server lists."""
        return self._tools

    async def serve(self):
        """Serves the tools over stdio until the client disconnects."""
        server = self._tools.server(NAME)["instance"]
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
