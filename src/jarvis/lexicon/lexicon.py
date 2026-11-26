import time

from jarvis.config import JarvisConfig
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.lexicon_seed import LexiconSeed
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.personality.owner_name import OwnerName

SHARED = "shared"


class Lexicon:
    """The names and terms Jarvis hears: the stored terms, the seed file and the owner's name.

    Terms belong to person `shared`, in the `lexicon_terms` table where the turn log finds the
    term of each correction. `matcher` corrects every transcript, and the name search reads it
    before a turn exists. `start` plants the seed file's terms and the owner's name, each of its
    words a term too when it has several, as `active` terms under their stored ids when their
    spelling is stored and as new rows otherwise, then loads the matcher with the shared `known`
    and `active` terms, the seed file's aliases and the owner's stored `active` and `blocked`
    aliases.
    """

    def __init__(self, store: MemoryStore, owner: OwnerName, config: JarvisConfig) -> None:
        self._store = store
        self._owner = owner
        self._seed = LexiconSeed(config.lexicon.seed)
        self.matcher = LexiconMatcher(config.lexicon, OrdinaryWords(config.paths.models_dir))

    async def start(self) -> None:
        """Plants the seed terms and the owner's name, then loads the matcher."""
        lexicon = self._store.lexicon
        stored = {
            PhoneticKey.spelling(term.term): term
            for term in await lexicon.terms(SHARED, ["known", "active", "retired"])
        }
        seed_terms, seed_aliases = self._seed.load()
        ids: dict[str, str] = {}
        for term in [*seed_terms, *self._owner_terms()]:
            existing = stored.get(PhoneticKey.spelling(term.term))
            if existing is None:
                await lexicon.upsert_term(term.model_copy(update={"person_id": SHARED}))
                ids[term.term_id] = term.term_id
                continue
            ids[term.term_id] = existing.term_id
            if (existing.source, existing.state) != (term.source, "active"):
                await lexicon.upsert_term(
                    existing.model_copy(update={"source": term.source, "state": "active"})
                )
        aliases = [
            alias.model_copy(update={"term_id": ids[alias.term_id]}) for alias in seed_aliases
        ]
        aliases += await lexicon.aliases(OWNER, ["active", "blocked"])
        self.matcher.load(await lexicon.terms(SHARED, ["known", "active"]), aliases)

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
                term=word,
                kind="name",
                source="owner_typed",
                state="active",
                hits=0,
                created_ts=now,
                last_seen_ts=None,
            )
            for word in names
        ]
