"""The steps a stand-in mind takes in one turn."""


def say(text: str) -> tuple:
    """Speaks `text` through the `speak` tool."""
    return ("tool", "speak", {"text": text})


def use(name: str, /, **args) -> tuple:
    """Calls the `jarvis` tool `name`."""
    return ("tool", name, args)


def silent() -> tuple:
    """Answers that the words were for someone else."""
    return ("text", "<|nothing|>")


def write(text: str) -> tuple:
    """Writes plain text, the reply of a one-shot session."""
    return ("text", text)


def wait(event) -> tuple:
    """Holds the turn until `event` is set."""
    return ("wait", event)


def lose() -> tuple:
    """Loses the connection to Claude."""
    return ("lose",)
