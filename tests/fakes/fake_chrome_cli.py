"""A stand-in for the bundled CLI's `--claude-in-chrome-mcp` server, for bridge tests.

`FAKE_CHROME_COUNTER` names a file that gains one line per `list_connected_browsers` call;
the first `FAKE_CHROME_EMPTY` calls answer an empty list, every later call lists one local
browser.
"""

import json
import os
import sys
from pathlib import Path


def main() -> None:
    """Answers the MCP handshake and the listing from stdin until it closes."""
    counter = Path(os.environ["FAKE_CHROME_COUNTER"])
    empty = int(os.environ["FAKE_CHROME_EMPTY"])
    for line in sys.stdin:
        message = json.loads(line)
        ident = message.get("id")
        method = message.get("method")
        if ident is None:
            continue
        if method == "initialize":
            result = {
                "protocolVersion": message["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-chrome", "version": "0"},
            }
        elif method == "tools/list":
            result = {"tools": []}
        elif method == "tools/call":
            with counter.open("a") as file:
                file.write("call\n")
            calls = len(counter.read_text().splitlines())
            browsers = [] if calls <= empty else [{"deviceId": "d", "isLocal": True}]
            result = {"content": [{"type": "text", "text": json.dumps(browsers)}]}
        else:
            result = {}
        print(json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}), flush=True)


if __name__ == "__main__":
    main()
