from jarvis.brain.owner_tools import OwnerTools
from tests.fakes.served import served


class FakeOwner:
    """Owner name that records the names it learns."""

    def __init__(self):
        self.learned: list[str] = []

    async def learn(self, name: str) -> None:
        """Records `name`."""
        self.learned.append(name)


class FakeLexicon:
    """Lexicon that records the names it takes."""

    def __init__(self):
        self.names: list[str] = []

    async def add_name(self, name: str) -> None:
        """Records `name`."""
        self.names.append(name)


async def test_owner_name_writes_the_name_to_the_owner_and_the_lexicon():
    owner, lexicon = FakeOwner(), FakeLexicon()
    [definition] = served(OwnerTools(owner, lexicon).tools)
    result = await definition.handler({"name": " Tavros "})
    assert definition.name == "owner_name"
    assert owner.learned == lexicon.names == ["Tavros"]
    assert result["content"][0]["text"] == (
        "Saved: the owner is Tavros. The name holds from the next session."
    )
