"""The Mac's scripting, answered by rules: every `osascript` and `open` call lands here."""

from jarvis.mac.osa_error import OsaError


class FakeMac:
    """Records each command and answers it by the first rule whose marker its text holds.

    `rule(marker, answer)` adds a rule; `answer` is the output, or an async function of the
    script's arguments that returns it.
    """

    def __init__(self):
        self.calls: list[tuple[str, ...]] = []
        self.rules: list[tuple[str, object]] = [(".running()", "true"), ("frontmost:true", "")]

    def rule(self, marker: str, answer):
        """Answers calls holding `marker` with `answer`, ahead of earlier rules."""
        self.rules.insert(0, (marker, answer))

    def ran(self, marker: str) -> list[tuple[str, ...]]:
        """The arguments of each call whose script holds `marker`."""
        return [_args(command) for command in self.calls if marker in " ".join(command)]

    async def run(self, *command: str) -> str:
        """Plays one `osascript` or `open` command."""
        self.calls.append(command)
        text = " ".join(command)
        for marker, answer in self.rules:
            if marker in text:
                return await answer(*_args(command)) if callable(answer) else answer
        raise OsaError("the scripted Mac has no answer", 1)


def _args(command: tuple[str, ...]) -> tuple[str, ...]:
    return command[command.index("--") + 1 :] if "--" in command else command[1:]
