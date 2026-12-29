from enum import StrEnum


class Act(StrEnum):
    """What a tool does, by consequence; the permission of each tool follows from it.

    `LOOK` changes nothing of the owner's: it reads, moves a view, or keeps Jarvis's own memory,
    reminders and agents. `CHANGE` changes something of his that he can change back. `JUDGED` is
    one-way or arbitrary. `SEND` leaves in his name, after a preview and its code.

    Under `claude.permissions: auto` every tool is served, `LOOK` and `CHANGE` run at once and the
    permission classifier judges each `JUDGED` and `SEND` call. Under `safe` the `LOOK` tools
    alone are served.
    """

    LOOK = "look"
    CHANGE = "change"
    JUDGED = "judged"
    SEND = "send"
