"""Chrome, which the CLI's browser extension drives: Jarvis opens it and waits for its bridge."""

from collections.abc import Mapping
from pathlib import Path

from jarvis.mac.app_launcher import POLL_S, AppLauncher
from jarvis.mac.chrome.chrome_bridge import ChromeBridge
from jarvis.mac.chrome.chrome_opener import BRIDGE_DIR, BUNDLE, READY_S, ChromeOpener
from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.osa_runner import OsaRunner

LINE = "Chrome: his Chrome through the Claude in Chrome extension: tabs, pages, clicks, forms."
"""Chrome's line in System 1's prompt."""


def chrome_opener(
    runner: OsaRunner,
    launcher: AppLauncher,
    keeper: FocusKeeper,
    env: Mapping[str, str],
) -> ChromeOpener:
    """Returns the opener over the bundled CLI's bridge.

    Args:
        runner: Runs the scripts and commands.
        launcher: Tells whether Chrome runs.
        keeper: Gives the front back after a launch.
        env: What the bridge adds to the bundled CLI's process environment.
    """
    import claude_agent_sdk

    cli = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    return ChromeOpener(
        runner,
        launcher,
        keeper,
        BUNDLE,
        POLL_S,
        READY_S,
        sockets=BRIDGE_DIR,
        bridge=ChromeBridge(cli, env),
    )
