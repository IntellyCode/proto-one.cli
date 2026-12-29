from jarvis.brain.owner_tools import OwnerTools
from tests.fakes.served import served


class FakeOwner:
    """Owner name that records the names it learns."""

    def __init__(self):
        self.learned: list[str] = []

    async def learn(self, name: str) -> None:
        """Records `name`."""
        self.learned.append(name)


async def test_owner_name_writes_the_name_through_the_owner_and_says_when_it_holds():
    owner = FakeOwner()
    [definition] = served(OwnerTools(owner).tools)
    result = await definition.handler({"name": " Tavros "})
    assert definition.name == "owner_name"
    assert owner.learned == ["Tavros"]
    assert result["content"][0]["text"] == (
        "Saved: the owner is Tavros. The name holds from the next session."
    )
