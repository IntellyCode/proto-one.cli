from jarvis.memory.person_store import PersonStore
from jarvis.personality.owner_name import OwnerName


def owner(name: str | None = "Alex", persons: PersonStore | None = None) -> OwnerName:
    """Returns an `OwnerName` holding `name`, over `persons` for a test that learns a name."""
    named = OwnerName(persons)
    named.name = name
    return named
