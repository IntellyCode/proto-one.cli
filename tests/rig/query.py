"""One query a session received."""

from dataclasses import dataclass


@dataclass
class Query:
    """The prompt, its turn context and the transcript the session held when it arrived."""

    client: object
    prompt: str
    context: str
    history: list[tuple]

    @property
    def kind(self) -> str:
        """`system1`, `agent` or `pass`."""
        return self.client.kind

    @property
    def text(self) -> str:
        """The turn context and the prompt."""
        return f"{self.context}\n{self.prompt}"

    def holds(self) -> str:
        """Everything the session holds, as one text."""
        return "\n".join(str(entry[1:]) for entry in self.history)

    def users(self) -> list[str]:
        """The user messages of the transcript."""
        return [entry[2] for entry in self.history if entry[1] == "user"]

    def spoken(self) -> list[str]:
        """The texts of the `speak` calls in the transcript."""
        return [
            entry[4]["text"]
            for entry in self.history
            if entry[1] == "call" and entry[3].endswith("speak")
        ]
