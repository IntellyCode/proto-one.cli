from jarvis.contracts import Person
from jarvis.personality.owner_name import OWNER_LABEL


def display(person: Person) -> str:
    """Returns the label of `person`: its name, `Guest N`, or "the owner" for the unnamed owner."""
    if person.name is not None:
        return person.name
    if person.guest_number is None:
        return OWNER_LABEL
    return f"Guest {person.guest_number}"
