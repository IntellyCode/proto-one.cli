import time

from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import SHARED
from jarvis.lexicon.curation_state import ALIAS_STATES
from jarvis.lexicon.lexicon_seed import seed_alias
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER


class NameAliases:
    """Plants a preset's mishearings of the assistant's name as active aliases of `name`.

    The name is the shared term spelled `name`; a store without it gains it as an active `name`
    term of source `seed`. Each alias passes `guard` against the stored terms and becomes an
    active alias of the owner at confidence 1 with an `accept_alias` revision by `seed`. An alias
    already stored for the name, in any state, keeps its row, so a second run writes nothing.
    """

    def __init__(self, store: MemoryStore, guard: AliasGuard, name: str) -> None:
        self._store = store
        self._guard = guard
        self._name = name

    async def plant(self, aliases: list[str]) -> list[str]:
        """Plants `aliases` and returns one line per alias: added, kept or refused with reason."""
        lexicon = self._store.lexicon
        terms = await lexicon.terms(SHARED, ["known", "active", "retired"])
        key = PhoneticKey.spelling(self._name)
        term = next((t for t in terms if PhoneticKey.spelling(t.term) == key), None)
        now = time.time()
        lines = []
        async with self._store.pass_scope(None, None) as scope:
            if term is None:
                term = LexiconTerm(
                    term_id=new_id("L"),
                    person_id=SHARED,
                    term=self._name,
                    kind="name",
                    source="seed",
                    state="active",
                    hits=0,
                    created_ts=now,
                    last_seen_ts=None,
                )
                terms.append(term)
                await scope.lexicon.upsert_term(term)
                await scope.lexicon.append_revision(
                    _revision(term.term_id, "add_term", now, SHARED)
                )
            self._guard.load(terms)
            stored = {
                PhoneticKey.spelling(alias.alias)
                for alias in await lexicon.aliases(OWNER, ALIAS_STATES)
                if alias.term_id == term.term_id
            }
            for alias in aliases:
                if PhoneticKey.spelling(alias) in stored:
                    lines.append(f"{alias}: kept")
                elif reason := self._guard.refuses(alias, term, set()):
                    lines.append(f"{alias}: refused, {reason}")
                else:
                    row = seed_alias(term.term_id, alias, "active", now)
                    await scope.lexicon.upsert_alias(row)
                    await scope.lexicon.append_revision(
                        _revision(row.alias_id, "accept_alias", now, OWNER)
                    )
                    lines.append(f"{alias}: added")
        return lines


def _revision(target_id: str, op: str, ts: float, person_id: str) -> LexiconRevision:
    return LexiconRevision(
        rev_id=new_id("X"),
        person_id=person_id,
        target_id=target_id,
        op=op,
        author="seed",
        model=None,
        reason="Listed in the preset.",
        evidence=[],
        confidence=None,
        run_id=None,
        ts=ts,
    )
