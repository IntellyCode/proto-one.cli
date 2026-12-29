from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from jarvis.mac.context import MacContext
from jarvis.tools import Tool


@dataclass(frozen=True)
class App:
    """One app as tools: what its folder declares.

    Attributes:
        switch: The `automation` switch that serves it.
        line: Its line in System 1's prompt.
        look_line: Its line under `claude.permissions: safe`, naming what is served there.
        tools: Builds its tools. Frameworks are imported inside, so declaring loads none.
        automation: The apps macOS asks the Automation permission for, by name.
        windows: Name to bundle id of the apps `show_app` brings forward.
    """

    switch: str
    line: str
    look_line: str
    tools: Callable[[MacContext], list[Tool]]
    automation: tuple[str, ...] = ()
    windows: Mapping[str, str] = field(default_factory=dict)
