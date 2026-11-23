"""A stand-in helper module on `HelperChannel`, for lifecycle tests.

The spec holds `plan`, a list of acts, one per run (the last act repeats), and `counter`, a file
that gains one `<pid>` line per run. An act is `events` (ready, the spec's `events`, then wait for
close), `failed`, `early` (exit before ready), `crash` (ready, one event, exit 1), `exit3` (ready,
exit 3), `wake` (ready, three wake bytes, wait), `slow` (no ready line) or `print` (a print before
ready).
"""

import os
import sys
import time
from pathlib import Path

from jarvis.helpers.helper_channel import HelperChannel


def main() -> None:
    """Runs the act the spec's plan names for this run."""
    channel = HelperChannel()
    spec = channel.read_spec()
    counter = Path(spec["counter"])
    with counter.open("a") as file:
        file.write(f"{os.getpid()}\n")
    run = len(counter.read_text().splitlines())
    plan = spec["plan"]
    act = plan[min(run, len(plan)) - 1]
    if act == "failed":
        channel.failed("boom")
        sys.exit(1)
    if act == "early":
        sys.exit(2)
    if act == "slow":
        time.sleep(30)
    if act == "print":
        print("library noise")
    channel.ready(run=run, pid=os.getpid(), **spec.get("ready", {}))
    if act == "exit3":
        os._exit(3)
    for event in spec.get("events", []):
        channel.event(**event)
    if act == "crash":
        os._exit(1)
    if act == "wake":
        for _ in range(3):
            channel.wake()
    channel.wait_closed()
    print("closed", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
