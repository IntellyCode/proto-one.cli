from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jarvis.tools.act import Act

Run = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Tool:
    """One tool of the `jarvis` server.

    Attributes:
        name: The name the model calls.
        description: The text the model reads.
        schema: The JSON schema of the arguments.
        act: What a call does, which decides how it is let through.
        run: Takes the arguments and returns the MCP result. A `ValueError`, `RuntimeError` or
            `TimeoutError` it raises is answered as its message, marked as an error.
        agents: Whether Jarvis's agents hold the tool too; an act above `CHANGE` refuses it.
        reads: Whether a `LOOK` tool only reads, so the CLI runs its calls side by side
            (`readOnlyHint`).

    Raises:
        ValueError: `agents` or `reads` contradicts `act`, or a `SEND` tool takes no `confirm`
            code.
    """

    name: str
    description: str
    schema: dict[str, Any]
    act: Act
    run: Run
    agents: bool = False
    reads: bool = False

    def __post_init__(self):
        if self.agents and self.act not in (Act.LOOK, Act.CHANGE):
            raise ValueError(f"{self.name} is a {self.act} tool; agents hold look and change tools")
        if self.reads and self.act is not Act.LOOK:
            raise ValueError(f"{self.name} is a {self.act} tool; only a look tool reads")
        if self.act is Act.SEND and "confirm" not in self.schema.get("properties", {}):
            raise ValueError(f"{self.name} sends without a confirm code")
