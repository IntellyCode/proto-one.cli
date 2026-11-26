from jarvis.contracts.events.event import Event


class MindActivity(Event):
    """What System 1 is doing.

    `generating` is true while a generation of its session runs and `tool` while a tool call of
    that generation runs. `agents` is the number of agents that start or run.
    """

    generating: bool
    tool: bool
    agents: int = 0
