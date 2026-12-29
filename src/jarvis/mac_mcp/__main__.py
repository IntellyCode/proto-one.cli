import argparse
import sys
from pathlib import Path

import anyio

from jarvis.config import ConfigError
from jarvis.mac_mcp.mac_mcp_config import MacMcpConfig
from jarvis.mac_mcp.mac_mcp_server import MacMcpServer


def main() -> None:
    """Runs the Mac tool server on stdio, with the YAML file named by `--config` when given."""
    parser = argparse.ArgumentParser(prog="jarvis-mac-mcp", description=MacMcpServer.__doc__)
    parser.add_argument("--config", type=Path, help="the YAML settings file")
    arguments = parser.parse_args()
    try:
        config = MacMcpConfig.load(arguments.config)
    except ConfigError as error:
        sys.exit(f"jarvis-mac-mcp: {error}")
    for notice in config.notices:
        print(f"jarvis-mac-mcp: {notice}", file=sys.stderr)
    anyio.run(MacMcpServer(config).serve)


if __name__ == "__main__":
    main()
