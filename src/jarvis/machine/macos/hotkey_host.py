import os
import sys
import threading

from jarvis.helpers.helper_channel import HelperChannel
from jarvis.machine.macos.carbon_hotkeys import CarbonHotKeys

STATUS_NAMES = {0: "noErr", -9878: "eventHotKeyExistsErr", -9879: "eventHotKeyInvalidErr"}


def status_name(status: int) -> str:
    """Names an OSStatus of the hot-key API; other codes print as numbers."""
    return STATUS_NAMES.get(status, str(status))


def register_all(
    hot_keys: CarbonHotKeys, names: list[str], keys: list[tuple[int, int]]
) -> list[str]:
    """Registers each `(modifiers, code)` pair and returns one `name status` line per key."""
    return [
        f"{name} {status_name(hot_keys.register(index, modifiers, code))}"
        for index, (name, (modifiers, code)) in enumerate(zip(names, keys, strict=True))
    ]


def serve() -> None:
    """Registers the spec's keys, reports ready and runs until stdin ends.

    The spec holds `keys`, a list of `{name, modifiers, code}`. Each press writes
    `{"event": {"key": name}}`; the ready line carries the handler's status and each key's
    status by name; a registration failure also goes to stderr as one line.
    """
    channel = HelperChannel()
    keys = channel.read_spec()["keys"]
    names = [key["name"] for key in keys]
    hot_keys = CarbonHotKeys()
    handler = hot_keys.install(lambda index: channel.event(key=names[index]))
    lines = register_all(hot_keys, names, [(key["modifiers"], key["code"]) for key in keys])
    for line in lines:
        if not line.endswith("noErr"):
            print(f"Hot key registration failed: {line}", file=sys.stderr, flush=True)
    channel.ready(handler=status_name(handler), keys=dict(line.split(" ", 1) for line in lines))
    threading.Thread(target=_leave, args=(channel,), daemon=True).start()
    hot_keys.run()


def _leave(channel: HelperChannel) -> None:
    channel.wait_closed()
    os._exit(0)


if __name__ == "__main__":
    serve()
