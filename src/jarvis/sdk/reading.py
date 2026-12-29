from dataclasses import dataclass
from pathlib import Path

from jarvis.tools import Access, Toolset


@dataclass(frozen=True)
class Reading:
    """What a one-question session reads with.

    Args:
        toolset: The tools of the `jarvis` server.
        access: The path rules of the session's file tools.
        settings_dir: The folder that receives the session's settings file.
    """

    toolset: Toolset
    access: Access
    settings_dir: Path
