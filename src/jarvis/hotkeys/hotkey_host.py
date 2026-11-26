import os
import sys
import threading

from jarvis.helpers.helper_channel import HelperChannel
from jarvis.hotkeys.carbon_hotkeys import CarbonHotKeys
from jarvis.hotkeys.key_tap import KeyTap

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


def check(arguments: list[str]) -> int:
    """Registers and unregisters each `name=combination` and prints `name status` per key.

    Returns 1 when a status is not `noErr`.
    """
    from jarvis.hotkeys.key_combo import KeyCombo

    pairs = [argument.split("=", 1) for argument in arguments]
    combos = [KeyCombo.parse(text) for _, text in pairs]
    hot_keys = CarbonHotKeys()
    lines = register_all(
        hot_keys, [name for name, _ in pairs], [(c.modifiers, c.code) for c in combos]
    )
    hot_keys.release()
    print("\n".join(lines))
    return int(any(not line.endswith("noErr") for line in lines))


def serve() -> None:
    """Registers the spec's keys, starts the key tap, reports ready and runs until stdin ends.

    The spec holds `keys`, a list of `{name, modifiers, code}`. Each press writes
    `{"event": {"key": name}}`, and each event the key tap reports writes
    `{"event": {"tap": kind}}`; the ready line carries the handler's status, each key's status
    by name, `tap`, `on` or `off`, and `access`, `granted` or `missing` for Input Monitoring; a
    registration failure also goes to stderr as one line.
    The command `{"tap": "request"}` runs `answer`.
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
    tap = KeyTap()
    tapped = tap.start(lambda kind: channel.event(tap=kind))
    channel.ready(
        handler=status_name(handler),
        keys=dict(line.split(" ", 1) for line in lines),
        tap="on" if tapped else "off",
        access="granted" if tap.granted() else "missing",
    )
    threading.Thread(target=_leave, args=(channel, tap), daemon=True).start()
    hot_keys.run()


def answer(command: dict[str, str], tap: KeyTap, channel: HelperChannel) -> None:
    """Answers `{"tap": "request"}`: requests Input Monitoring, rechecks it and reports it.

    The request shows the system prompt when macOS allows it. With Input Monitoring granted, the
    tap is recreated. The report is
    `{"event": {"access": {"tap": "on"|"off", "prompted": bool, "granted": bool}}}`, where
    `prompted` says the system prompt appeared for this request and `granted` says whether
    Input Monitoring is granted after it.
    """
    if command != {"tap": "request"}:
        return
    prompted = tap.request_access()
    granted = tap.granted()
    tapped = granted and tap.restart(lambda kind: channel.event(tap=kind))
    channel.event(
        access={"tap": "on" if tapped else "off", "prompted": prompted, "granted": granted}
    )


def _leave(channel: HelperChannel, tap: KeyTap) -> None:
    channel.wait_closed(lambda command: answer(command, tap, channel))
    os._exit(0)


def main() -> None:
    """Runs the hot-key helper, or with `--check name=combination ...` checks the keys."""
    if sys.argv[1:2] == ["--check"]:
        sys.exit(check(sys.argv[2:]))
    serve()


if __name__ == "__main__":
    main()
