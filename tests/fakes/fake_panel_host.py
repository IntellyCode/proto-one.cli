"""A stand-in for `jarvis.panel.panel_host` over the same pipes, for tests."""

import sys

from jarvis.panel.panel_command import PanelCommand
from jarvis.panel.panel_event import PanelEvent


def write(event: PanelEvent):
    """Writes `event` as one JSON line on stdout."""
    print(event.model_dump_json(), flush=True)


def show(command: PanelCommand, panels: set[str], mode: str):
    """Answers one `show` of `command` in `mode`, keeping its panel in `panels`."""
    if mode == "no-display":
        write(PanelEvent(event="error", seq=command.seq, panel=command.panel, message="no_display"))
        return
    if "hang" in command.title:
        return
    if "crash" in command.title:
        sys.exit(3)
    if "load-error" in command.title:
        write(
            PanelEvent(
                event="error", seq=command.seq, panel=command.panel, message="load: boom"
            )
        )
        return
    panels.add(command.panel)
    write(PanelEvent(event="shown", seq=command.seq, panel=command.panel))
    if "owner-closes" in command.title:
        write(PanelEvent(event="closed", seq=command.seq, panel=command.panel))
    if "stale-close" in command.title:
        write(PanelEvent(event="closed", seq=command.seq - 1, panel=command.panel))


def main() -> int:
    """Reads commands from stdin and answers them on stdout."""
    mode = next(
        (arg.split("=", 1)[1] for arg in sys.argv if arg.startswith("--mode=")), "normal"
    )
    if mode == "silent":
        sys.stdin.read()
        return 0
    panels: set[str] = set()
    write(PanelEvent(event="ready", seq=0, displays=0 if mode == "no-display" else 1))
    for line in sys.stdin:
        command = PanelCommand.model_validate_json(line)
        if command.op == "show":
            show(command, panels, mode)
        elif command.op == "release":
            panels.discard(command.panel)
            write(PanelEvent(event="hidden", seq=command.seq, panel=command.panel))
        else:
            write(PanelEvent(event="bye", seq=command.seq))
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
