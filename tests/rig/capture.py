"""The client options every kind of session opens with, taken from one run of the app."""

import asyncio
from pathlib import Path

import pytest

from jarvis.config.interpretation_config import InterpretationConfig
from tests.rig.rig import Rig
from tests.rig.setup import scenario_config
from tests.rig.steps import say, use

AREAS = (
    "calendar",
    "mail",
    "music",
    "spotify",
    "terminal",
    "safari",
    "whatsapp",
    "books",
    "iwork",
    "screen",
)


def open_sessions(base_config, permissions: str, root: Path) -> "Opened":
    """Starts Jarvis with all Mac areas and the interpretations on, and one agent.

    Keeps what opened.

    The data folder lies inside the read root `root/home`, so only the policy closes it.
    """
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / "claude"))
        rig = Rig(scenario_config(base_config, root), monkeypatch)
        rig.set(
            paths={"wiki_dir": root / "home", "data_dir": root / "home" / "data"},
            claude={"permissions": permissions},
            automation=dict.fromkeys(AREAS, True),
            memory_file={"enabled": True},
            experimental={
                "interpretation": InterpretationConfig.model_validate(
                    rig.config.experimental.interpretation.model_dump() | {"enabled": True}
                )
            },
        )
        return asyncio.run(_run(rig, root))


async def _run(rig: Rig, root: Path) -> "Opened":
    memory = root / "home" / "data" / "memory"
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text("# Memory\n")
    rig.claude.mind = lambda query: [use("agent_start", task="Look.", title="Look"), say("On it.")]
    async with rig.run("text") as j:
        j.type("start an agent")
        await j.until(lambda: any(c.kind == "agent" for c in rig.claude.clients))
        await j.until(lambda: "On it." in j.screen)
    config = rig.config
    return Opened(
        root=root,
        wiki=config.paths.wiki_dir,
        data=config.paths.data_dir,
        workspace=config.paths.workspace_dir,
        system1=rig.claude.session("system1"),
        agent=rig.claude.session("agent"),
        passes=[c.options for c in rig.claude.clients if c.kind == "pass"],
    )


class Opened:
    """The options of System 1, of an agent and of each one-shot session, and the run's folders."""

    def __init__(self, **parts):
        self.__dict__.update(parts)
