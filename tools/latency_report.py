"""Print the per-turn latency table of a recorded dialogue.

Run from the repository root:

    uv run python -m tools.latency_report data/harness/events.json
"""

import argparse
import sys
from pathlib import Path

from tools.dialogue_report import DialogueReport


def main(argv: list[str] | None = None) -> int:
    """Reads the event log at the given path and prints its table."""
    parser = argparse.ArgumentParser(
        prog="latency_report", description="Print a recorded dialogue's latency table."
    )
    parser.add_argument("events", type=Path, help="the events.json of one run")
    args = parser.parse_args(argv)
    print(DialogueReport.read(args.events).render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
