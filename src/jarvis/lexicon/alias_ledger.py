from jarvis.contracts.literals import AliasState
from jarvis.contracts.records.lexicon_alias import LexiconAlias
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER

SHARED = "shared"


class AliasLedger:
    """Reads aliases across people: the aliases of chosen people or of everyone Jarvis knows."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def of(self, person_ids: list[str], states: list[AliasState]) -> list[LexiconAlias]:
        """Returns the aliases in `states` of each person of `person_ids`, person by person."""
        return [
            alias
            for person_id in dict.fromkeys(person_ids)
            for alias in await self._store.lexicon.aliases(person_id, states)
        ]

    async def everyone(self, states: list[AliasState]) -> list[LexiconAlias]:
        """Returns the aliases in `states` of the owner and of every stored person."""
        people = await self._store.persons.persons()
        return await self.of([OWNER, *(person.person_id for person in people)], states)
