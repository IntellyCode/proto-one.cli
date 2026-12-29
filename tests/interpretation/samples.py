import asyncio
import shutil
from collections.abc import Callable

from jarvis.config import JarvisConfig
from jarvis.memory import MemoryStore
from jarvis.sdk.run_result import RunResult
from tests.brain.conftest import REPO_CONFIG
from tests.fakes.fake_gateway import UseTool
from tests.memory.samples import turn

NOW = 1_780_000_000.0
RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.5, stop_reason="end_turn", is_error=False, result=""
)


class Clock:
    """A clock a test moves by hand."""

    def __init__(self, now: float):
        self.now = now
        self._moved = asyncio.Event()

    def __call__(self) -> float:
        """Returns the set time."""
        return self.now

    async def sleep(self, seconds: float):
        """Waits, however long was asked for, until the clock is moved."""
        await self._moved.wait()

    def move(self, now: float):
        """Sets the time and wakes every sleeper."""
        self.now = now
        moved, self._moved = self._moved, asyncio.Event()
        moved.set()


def shipped(config: JarvisConfig, names: tuple[str, ...]):
    """Copies the shipped prompts `names` into the config folder of `config`."""
    for name in names:
        shutil.copy(REPO_CONFIG / "prompts" / name, config.paths.config_dir / "prompts")


async def say(memory: MemoryStore, turn_id: str, ts: float, text: str):
    """Stores one turn of the owner, in a conversation of its own."""
    await memory.conversations.open(f"C-{turn_id}", ts)
    await memory.turns.append(turn(turn_id, f"C-{turn_id}", ts, text, speaker="user"))


async def until(condition: Callable[[], bool]):
    """Yields to the event loop until `condition` holds, for five seconds at most."""
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0)


def hands_on(*names: str) -> list:
    """Returns a finder's script that hands on the subjects `names`."""
    calls = [
        UseTool("interpret_subject", name=name, subject=f"The {name}.", where_to_look="Monday.")
        for name in names
    ]
    return [*calls, RESULT]


def saves(title: str, text: str = "You asked for it.") -> list:
    """Returns an interpreter's script that saves an interpretation."""
    call = UseTool(
        "save_interpretation", title=title, summary="In short.", waits_for_owner=True, text=text
    )
    return [call, RESULT]


def answers(gateway, job_id: str) -> list[str]:
    """Returns the texts of the tool answers of the session `job_id`."""
    return [result["content"][0]["text"] for job, _, result in gateway.answers if job == job_id]
