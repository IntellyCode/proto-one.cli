from dataclasses import dataclass


@dataclass(frozen=True)
class ReflexSegments:
    """The texts the reflex embeds for one finished turn.

    `previous` is the embedding text of the assistant's previous line, None when the conversation
    starts with the owner. `user` holds the embedding texts of the owner's sentence segments.
    """

    previous: str | None
    user: list[str]
