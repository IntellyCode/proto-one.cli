from jarvis.contracts import Person
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.memory.person_store import OWNER
from tests.lexicon.samples import alias


class FakeLexicon:
    """Returns the aliases of each person in the given states, recording every call."""

    def __init__(self, aliases):
        self._aliases = aliases
        self.calls = []

    async def aliases(self, person_id, states):
        """Returns the aliases of `person_id` in `states`, recording the call."""
        self.calls.append((person_id, list(states)))
        return [item for item in self._aliases.get(person_id, []) if item.state in states]


class FakePersons:
    """Returns the stored people handed to it."""

    def __init__(self, people):
        self._people = people

    async def persons(self):
        """Returns the stored people."""
        return list(self._people)


class FakeStore:
    """The `lexicon` and `persons` attributes `AliasLedger` reads."""

    def __init__(self, lexicon, persons):
        self.lexicon = lexicon
        self.persons = persons


async def test_of_lists_each_persons_aliases_once_for_repeated_ids():
    lexicon = FakeLexicon(
        {
            "P-1": [alias("nights", "L-1", "candidate", person_id="P-1")],
            "P-2": [alias("knight", "L-2", "candidate", person_id="P-2")],
        }
    )
    ledger = AliasLedger(FakeStore(lexicon, FakePersons([])))
    found = await ledger.of(["P-1", "P-1", "P-2"], ["candidate"])
    assert [item.alias for item in found] == ["nights", "knight"]
    assert [call[0] for call in lexicon.calls] == ["P-1", "P-2"]


async def test_of_keeps_only_the_given_states():
    lexicon = FakeLexicon(
        {
            "P-1": [
                alias("nights", "L-1", "candidate", person_id="P-1"),
                alias("knight", "L-2", "active", person_id="P-1"),
            ]
        }
    )
    ledger = AliasLedger(FakeStore(lexicon, FakePersons([])))
    found = await ledger.of(["P-1"], ["candidate"])
    assert [item.alias for item in found] == ["nights"]


async def test_everyone_includes_the_owner_and_every_stored_person():
    lexicon = FakeLexicon({"owner": [], "P-1": [], "P-2": []})
    people = [
        Person(person_id="P-1", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None),
        Person(person_id="P-2", name="Maya", guest_number=2, created_ts=2.0, last_spoken_ts=None),
    ]
    ledger = AliasLedger(FakeStore(lexicon, FakePersons(people)))
    await ledger.everyone(["active"])
    assert [call[0] for call in lexicon.calls] == [OWNER, "P-1", "P-2"]
