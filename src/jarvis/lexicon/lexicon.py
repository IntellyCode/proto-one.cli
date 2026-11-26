import time

from jarvis.config import JarvisConfig
from jarvis.contracts.records.lexicon_alias import LexiconAlias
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
ALIAS_STATES = ["candidate", "active", "blocked", "retired"]
ALREADY_SAID = "You already said so; the reply ends here unless more was asked."


class Lexicon:
    """The names and terms Jarvis hears: the stored terms, the seed file and the owner's name.

    Terms belong to person `shared`, in the `lexicon_terms` table where the turn log finds the
    term of each correction. `matcher` corrects every transcript, and the name search reads it
    before a turn exists. `start` plants the seed file's terms and the owner's name, each of its
    words a term too when it has several, as `active` terms under their stored ids when their
    spelling is stored and as new rows otherwise, then loads the matcher with the shared `known`
    and `active` terms, the seed file's aliases and the owner's stored `active` and `blocked`
    aliases. `correct_now` takes the owner's correction of a misheard word: the corrected term
    and an active alias for the misheard word join the lexicon and the matcher.
    """

    def __init__(self, store: MemoryStore, owner: OwnerName, config: JarvisConfig) -> None:
        self._store = store
        self._owner = owner
        self._seed = LexiconSeed(config.lexicon.seed)
        self._seed_aliases: list[LexiconAlias] = []
        self._ordinary = OrdinaryWords(config.paths.models_dir)
        self.matcher = LexiconMatcher(config.lexicon, self._ordinary)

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
        self._seed_aliases = [
            alias.model_copy(update={"term_id": ids[alias.term_id]}) for alias in seed_aliases
        ]
        await self._reload()

    async def _reload(self) -> None:
        lexicon = self._store.lexicon
        self.matcher.load(
            await lexicon.terms(SHARED, ["known", "active"]),
            [*self._seed_aliases, *await lexicon.aliases(OWNER, ["active", "blocked"])],
        )

    async def correct_now(self, heard: str, meant: str) -> str:
        """Teaches the lexicon that `heard` stands for `meant` and reloads the matcher.

        `meant` becomes an active term with source `correction` when its spelling is new, and
        `heard` an active alias of it at confidence 0.9. A `heard` that is a single ordinary word
        or spells a stored term stays as heard.

        Returns:
            A short line for the responder.
        """
        lexicon = self._store.lexicon
        stored = {
            PhoneticKey.spelling(term.term): term
            for term in await lexicon.terms(SHARED, ["known", "active", "retired"])
        }
        if PhoneticKey.spelling(heard) in stored:
            return f"{heard} is a stored term; it stays as heard. {ALREADY_SAID}"
        if len(heard.split()) == 1 and self._ordinary.contains(heard):
            return f"{heard} is an ordinary word; it stays as heard. {ALREADY_SAID}"
        now = time.time()
        term = stored.get(PhoneticKey.spelling(meant))
        if term is None:
            term = LexiconTerm(
                term_id=new_id("L"),
                person_id=SHARED,
                term=meant,
                kind="phrase" if " " in meant else "term",
                source="correction",
                state="active",
                hits=0,
                created_ts=now,
                last_seen_ts=None,
            )
        else:
            term = term.model_copy(update={"state": "active"})
        await lexicon.upsert_term(term)
        known = {
            (alias.alias, alias.term_id): alias
            for alias in await lexicon.aliases(OWNER, ALIAS_STATES)
        }
        alias = known.get((heard, term.term_id)) or LexiconAlias(
            alias_id=new_id("AL"),
            term_id=term.term_id,
            person_id=OWNER,
            alias=heard,
            state="active",
            confidence=0.9,
            evidence=[],
            n_conversations=0,
            hits=0,
            undone=0,
            created_ts=now,
            accepted_ts=now,
            retired_ts=None,
            retired_reason=None,
        )
        accepted = {"state": "active", "accepted_ts": now, "retired_ts": None}
        await lexicon.upsert_alias(alias.model_copy(update={**accepted, "retired_reason": None}))
        await self._reload()
        return f"Saved: {heard} now reads as {term.term}. {ALREADY_SAID}"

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
