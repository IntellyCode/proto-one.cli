import time

from jarvis.config import JarvisConfig
from jarvis.contracts.literals import AliasState
from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.lexicon_curator import LexiconCurator
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.lexicon_seed import LexiconSeed
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.lexicon.wiki_harvest import WikiHarvest
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.wiki import WikiReader

OWNER = "owner"
ALIAS_STATES: list[AliasState] = ["candidate", "active", "blocked", "retired"]


class Lexicon:
    """The owner's names and terms: matcher, seed file, wiki harvest and curation.

    `matcher` corrects every final transcript from the snapshot of the stored terms and aliases,
    which reloads after every write.
    """

    def __init__(
        self,
        store: MemoryStore,
        reader: WikiReader,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        config: JarvisConfig,
    ):
        self._store = store
        self._owner = config.owner.name
        ordinary = OrdinaryWords(config.paths.models_dir)
        self.matcher = LexiconMatcher(config.lexicon, ordinary, config.words)
        self._guard = AliasGuard(config.lexicon, ordinary, config.words)
        self._seed = LexiconSeed(config.lexicon.seed)
        self._harvest = WikiHarvest(reader, store)
        self._curator = LexiconCurator(
            store, gateway, prompts, config, self.matcher, self._guard, ordinary
        )
        self._active: list[LexiconTerm] = []

    async def start(self):
        """Plants the seed file and the owner's name, harvests the wiki, and loads the matcher.

        The harvest runs when no term with source `wiki` exists. The owner's name from
        `owner.name`, and each of its words when it has several, are active terms with source
        `owner_typed`. A planted term already stored under its spelling turns `active` with the
        planted source; a seed alias already stored for its term keeps its stored state.
        """
        await self._plant()
        terms = await self._store.lexicon.terms(OWNER, ["known", "active", "retired"])
        if not any(term.source == "wiki" for term in terms):
            await self._harvest.run()
        await self._reload()

    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str:
        """Serves the `lexicon_correct` tool through `LexiconCurator.correct_now` and reloads.

        Returns:
            A short line for the responder.
        """
        line = await self._curator.correct_now(heard, meant, turn_id)
        await self._reload()
        return line

    async def curate(self):
        """Runs the light-tier curation pass, then reloads the matcher."""
        await self._curator.run()
        await self._reload()

    async def harvest(self):
        """Runs the daily wiki harvest, then reloads the matcher."""
        await self._harvest.run()
        await self._reload()

    def terms_line(self, budget_tokens: int) -> str:
        """Returns "Names and terms {owner} uses: ..." over the active terms, most heard first.

        The line holds as many terms as fit in `budget_tokens` at 4 characters per token, and is
        empty when no term fits.
        """
        line = f"Names and terms {self._owner} uses: "
        terms: list[str] = []
        for term in self._active:
            if len(line) + len(", ".join([*terms, term.term])) > 4 * budget_tokens:
                break
            terms.append(term.term)
        return line + ", ".join(terms) if terms else ""

    async def _plant(self):
        terms, aliases = self._seed.load()
        terms += self._owner_terms()
        lexicon = self._store.lexicon
        stored = {
            PhoneticKey.spelling(term.term): term
            for term in await lexicon.terms(OWNER, ["known", "active", "retired"])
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
                        _revision(term.term_id, "add_term", now, author)
                    )
                elif (existing.source, existing.state) != (term.source, "active"):
                    await scope.lexicon.upsert_term(
                        existing.model_copy(update={"source": term.source, "state": "active"})
                    )
                    await scope.lexicon.append_revision(
                        _revision(existing.term_id, "promote", now, author)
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
                        )
                    )

    def _owner_terms(self) -> list[LexiconTerm]:
        parts = self._owner.split()
        names = [self._owner, *parts] if len(parts) > 1 else [self._owner]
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

    async def _reload(self):
        terms = await self._store.lexicon.terms(OWNER, ["known", "active"])
        self.matcher.load(terms, await self._store.lexicon.aliases(OWNER, ["active", "blocked"]))
        self._guard.load(terms)
        self._active = sorted(
            (term for term in terms if term.state == "active"), key=lambda term: -term.hits
        )


def _revision(target_id: str, op: str, ts: float, author: str) -> LexiconRevision:
    return LexiconRevision(
        rev_id=new_id("X"),
        person_id=OWNER,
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
