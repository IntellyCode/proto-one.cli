import json
import re
from dataclasses import dataclass

from jarvis.agents import Agents
from jarvis.contracts import AgentAsked, AgentChanged, AgentFinished
from jarvis.ui.slot import Slot


@dataclass
class AgentStart:
    """The start of one agent: its block on the screen and the outcome that block shows.

    Either may arrive first.
    """

    block: Slot | None = None
    outcome: str = ""

    def show(self) -> None:
        """Writes the outcome into the block, once both are here."""
        if self.block is not None and self.outcome:
            self.block.set(result=self.outcome)


def agent_of(agents: Agents | None, name: str, args: str, result: str) -> tuple[str | None, str]:
    """Returns the agent the call `name` speaks of and the header of its block.

    Args:
        agents: The agents, None where blocks show the tool name alone.
        name: The tool name.
        args: The arguments of the call.
        result: The result of the call, which names the agent an `agent_start` started.

    Returns:
        The agent id, None when the call names no known agent, and `name` with its core.
    """
    agent_id, core = None, None
    if name == "agent_start" and agents is not None:
        if started := re.match(r"Core (\d+) \(id (\w+)\)", result):
            core, agent_id = started.groups()
    elif name.startswith("agent_") and agents is not None:
        try:
            ref = str(json.loads(args)["agent"])
        except (ValueError, KeyError, TypeError):
            return None, name
        try:
            record = agents.record(agents.resolve(ref))
            agent_id, core = record.agent_id, record.core
        except ValueError:
            if named := re.fullmatch(r"(?:core\s*)?(\d+)", ref.strip(), re.IGNORECASE):
                core = int(named.group(1))
    return agent_id, name if core is None else f"{name} · Core {core}"


def outcome_of(agents: Agents | None, event: AgentChanged | AgentFinished | AgentAsked) -> str:
    """Returns what `event` says of its agent's run, empty when it says nothing."""
    if agents is None:
        return ""
    try:
        label = agents.record(event.agent_id).label
    except ValueError:
        return ""
    match event:
        case AgentChanged(status="starting"):
            return f"{label} runs"
        case AgentChanged(status="stopped" | "failed" as status):
            return f"{label} {status}"
        case AgentFinished():
            return f"{label} finished"
        case AgentAsked():
            return f"{label} asks"
    return ""
