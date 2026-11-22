import json
import os
import signal
import sys
import threading
from typing import TextIO

from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
from loguru import logger
from PyObjCTools import AppHelper

from jarvis.hotkeys.carbon_hotkeys import NO_ERR, CarbonHotKeys
from jarvis.hotkeys.key_combo import KeyCombo

STATUS_NAMES = {0: "noErr", -9878: "eventHotKeyExistsErr", -9879: "eventHotKeyInvalidErr"}
QUIT_GRACE_S = 3.0


def status_name(status: int) -> str:
    """Names an OSStatus of the hot-key API; other codes print as numbers."""
    return STATUS_NAMES.get(status, str(status))


def register_all(hot_keys: CarbonHotKeys, names: list[str], combos: list[KeyCombo]) -> list[str]:
    """Registers each combination and returns one `name status` line per key."""
    return [
        f"{name} {status_name(hot_keys.register(index, combo))}"
        for index, (name, combo) in enumerate(zip(names, combos, strict=True))
    ]


def watch(stream: TextIO) -> None:
    """Leaves through the run loop when `stream` ends, and ends the process shortly after."""
    stream.read()
    AppHelper.callAfter(AppHelper.stopEventLoop)
    timer = threading.Timer(QUIT_GRACE_S, os._exit, (0,))
    timer.daemon = True
    timer.start()


def main() -> None:
    """Runs the hot-key helper.

    Each argument reads `name=combination`. The helper registers every key, writes
    `{"key": name}` on its stdout at each press, logs a registration failure by name and status
    on stderr, and runs until stdin closes. With `--check` it registers and unregisters every
    key, prints `name status` per key and exits with 1 when a status is not `noErr`.
    """
    args = sys.argv[1:]
    check = "--check" in args
    pairs = [arg.split("=", 1) for arg in args if arg != "--check"]
    names = [name for name, _ in pairs]
    combos = [KeyCombo.parse(text) for _, text in pairs]
    hot_keys = CarbonHotKeys()
    if check:
        lines = register_all(hot_keys, names, combos)
        hot_keys.release()
        print("\n".join(lines))
        sys.exit(any(not line.endswith("noErr") for line in lines))
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    out = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

    def pressed(index: int) -> None:
        out.write(json.dumps({"key": names[index]}) + "\n")

    status = hot_keys.install(pressed)
    if status != NO_ERR:
        logger.error("Hot-key handler failed: {}", status_name(status))
    for line in register_all(hot_keys, names, combos):
        if not line.endswith("noErr"):
            logger.error("Hot key registration failed: {}", line)
    threading.Thread(target=watch, args=(sys.stdin,), daemon=True).start()
    AppHelper.runEventLoop()
    hot_keys.release()


if __name__ == "__main__":
    main()
