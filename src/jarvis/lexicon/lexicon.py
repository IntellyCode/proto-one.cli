import time

from jarvis.config import JarvisConfig
from jarvis.contracts import Person
from jarvis.contracts.literals import AliasState
from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import SHARED, AliasLedger
from jarvis.lexicon.curation_state import ALIAS_STATES
from jarvis.lexicon.lexicon_curator import LexiconCurator
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.lexicon_seed import LexiconSeed
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.lexicon.wiki_harvest import WikiHarvest
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.wiki import WikiReader


class Lexicon:
    """The names and terms of the household: matchers, seed file, wiki harvest and curation.

    Terms belong to person `shared`; each alias belongs to the person who said it.
    `matcher` corrects every final transcript from the snapshot of the shared terms plus the
    aliases of the owner and of the people present, which reloads after every write and after
    `set_present`. `name_matcher` holds the shared terms plus the aliases of every person and
    serves the name search that runs before a speaker label exists.
    """

    def __init__(
        self,
        store: MemoryStore,
        reader: WikiReader,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        owner: OwnerName,
        config: JarvisConfig,
    ) -> None:
        self._store = store
        self._owner = owner
        ordinary = OrdinaryWords(config.paths.models_dir)
        self.matcher = LexiconMatcher(config.lexicon, ordinary, config.words)
        self.name_matcher = LexiconMatcher(config.lexicon, ordinary, config.words)
        self._guard = AliasGuard(config.lexicon, ordinary, config.words)
        self._seed = LexiconSeed(config.lexicon.seed)
        self._harvest = WikiHarvest(reader, store)
        self._ledger = AliasLedger(store)
        self._curator = LexiconCurator(
            store, gateway, prompts, owner, config, self.matcher, self._guard, ordinary
        )
        self._active: list[LexiconTerm] = []
        self._present: list[str] = []

    async def start(self) -> None:
        """Shares the owner's terms, plants the seed and the owner's name, and loads the matchers.

        The owner's term rows become `shared` rows with their ids, and the owner's aliases stay
        the owner's; the move reads its rows back before it commits and repeats as a no-op.
        The harvest runs when no term with source `wiki` exists. The owner's name, once known,
        and each of its words when it has several, are active terms with source `owner_typed`.
        A planted term already stored under its spelling turns `active` with the
        planted source; a seed alias already stored for its term keeps its stored state.
        """
        await self._share_terms()
        await self._plant()
        terms = await self._store.lexicon.terms(SHARED, ["known", "active", "retired"])
        if not any(term.source == "wiki" for term in terms):
            await self._harvest.run()
        await self._reload()

    async def set_present(self, people: list[Person]) -> None:
        """Reloads `matcher` with the aliases of the owner and of `people`."""
        self._present = [person.person_id for person in people]
        await self._reload()

    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str:
        """Serves the `lexicon_correct` tool through `LexiconCurator.correct_now` and reloads.

        Returns:
            A short line for the responder.
        """
        line = await self._curator.correct_now(heard, meant, turn_id)
        await self._reload()
        return line

    async def curate(self) -> None:
        """Runs the light-tier curation pass, then reloads the matcher."""
        await self._curator.run()
        await self._reload()

    async def harvest(self) -> None:
        """Runs the daily wiki harvest, then reloads the matcher."""
        await self._harvest.run()
        await self._reload()

    def terms_line(self, budget_tokens: int) -> str:
        """Returns "Names and terms {owner} uses: ..." over the active terms, most heard first.

        The line holds as many terms as fit in `budget_tokens` at 4 characters per token, and is
        empty when no term fits.
        """
        line = f"Names and terms {self._owner.label} uses: "
        terms: list[str] = []
        for term in self._active:
            if len(line) + len(", ".join([*terms, term.term])) > 4 * budget_tokens:
                break
            terms.append(term.term)
        return line + ", ".join(terms) if terms else ""

    async def _share_terms(self) -> None:
        owned = await self._store.lexicon.terms(OWNER, ["known", "active", "retired"])
        async with self._store.pass_scope(None, None) as scope:
            for term in owned:
                await scope.lexicon.upsert_term(term.model_copy(update={"person_id": SHARED}))

    async def _plant(self) -> None:
        terms, aliases = self._seed.load()
        terms += self._owner_terms()
        terms = [term.model_copy(update={"person_id": SHARED}) for term in terms]
        lexicon = self._store.lexicon
        stored = {
            PhoneticKey.spelling(term.term): term
            for term in await lexicon.terms(SHARED, ["known", "active", "retired"])
        }
        stored_aliases = {
            (alias.term_id, PhoneticKey.spelling(alias.alias))
            for alias in await lexicon.aliases(OWNER, ALIAS_STATES)
        }
        now = time.time()
        async with self._store.pass_scope(None, None) as scope:
            ids = {}
            for term in terms:
                existing = stored.get(PhoneticKey.spelling(term.term))
                ids[term.term_id] = term.term_id if existing is None else existing.term_id
                author = "seed" if term.source == "seed" else "owner"
                if existing is None:
                    await scope.lexicon.upsert_term(term)
                    await scope.lexicon.append_revision(
                        _revision(term.term_id, "add_term", now, author, SHARED)
                    )
                elif (existing.source, existing.state) != (term.source, "active"):
                    await scope.lexicon.upsert_term(
                        existing.model_copy(update={"source": term.source, "state": "active"})
                    )
                    await scope.lexicon.append_revision(
                        _revision(existing.term_id, "promote", now, author, SHARED)
                    )
            for alias in aliases:
                term_id = ids[alias.term_id]
                if (term_id, PhoneticKey.spelling(alias.alias)) not in stored_aliases:
                    await scope.lexicon.upsert_alias(alias.model_copy(update={"term_id": term_id}))
                    await scope.lexicon.append_revision(
                        _revision(
                            alias.alias_id,
                            "block_alias" if alias.state == "blocked" else "accept_alias",
                            now,
                            "seed",
                            OWNER,
                        )
                    )

    def _owner_terms(self) -> list[LexiconTerm]:
        name = self._owner.name
        if name is None:
            return []
        parts = name.split()
        names = [name, *parts] if len(parts) > 1 else [name]
        now = time.time()
        return [
            LexiconTerm(
                term_id=new_id("L"),
                term=name,
                kind="name",
                source="owner_typed",
                state="active",
                hits=0,
                created_ts=now,
                last_seen_ts=None,
            )
            for name in names
        ]

    async def _reload(self) -> None:
        states: list[AliasState] = ["active", "blocked"]
        terms = await self._store.lexicon.terms(SHARED, ["known", "active"])
        self.matcher.load(terms, await self._ledger.of([OWNER, *self._present], states))
        self.name_matcher.load(terms, await self._ledger.everyone(states))
        self._guard.load(terms)
        self._active = sorted(
            (term for term in terms if term.state == "active"), key=lambda term: -term.hits
        )


def _revision(target_id: str, op: str, ts: float, author: str, person_id: str) -> LexiconRevision:
    return LexiconRevision(
        rev_id=new_id("X"),
        person_id=person_id,
        target_id=target_id,
        op=op,
        author=author,
        model=None,
        reason="Listed in the seed file." if author == "seed" else "The owner's name.",
        evidence=[],
        confidence=None,
        run_id=None,
        ts=ts,
    )
