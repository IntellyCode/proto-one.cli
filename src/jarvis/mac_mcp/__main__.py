import argparse
from pathlib import Path

import anyio

from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig
from jarvis.mac_mcp.mac_mcp_server import MacMcpServer


def main() -> None:
    """Runs the Mac tool server on stdio, with the YAML file named by `--config` when given."""
    parser = argparse.ArgumentParser(prog="jarvis-mac-mcp", description=MacMcpServer.__doc__)
    parser.add_argument("--config", type=Path, help="the YAML settings file")
    arguments = parser.parse_args()
    anyio.run(MacMcpServer(MacMcpConfig.load(arguments.config)).serve)


if __name__ == "__main__":
    main()
