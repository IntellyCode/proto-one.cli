import asyncio
import time

from loguru import logger

from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.alias_ledger import SHARED
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore
from jarvis.wiki import WikiReader


class WikiHarvest:
    """Known terms from the wiki: concept page titles, author surnames and tags.

    A surname is the part of an author before the comma, or the author's last word; a blank
    author gives no surname. A tag's hyphens become spaces. Each spelling key enters once,
    concept titles first, then surnames, then tags; spellings already in the lexicon in any
    state stay as stored.
    """

    def __init__(self, reader: WikiReader, store: MemoryStore) -> None:
        self._reader = reader
        self._store = store

    async def run(self) -> None:
        """Stores every new wiki spelling as a `known` term with source `wiki`, in one pass.

        Each new term gets an `add_term` revision by `harvest`.
        """
        found = await asyncio.to_thread(self._scan)
        stored = await self._store.lexicon.terms(SHARED, ["known", "active", "retired"])
        keys = {PhoneticKey.spelling(term.term) for term in stored}
        now = time.time()
        added = []
        for text, kind in found:
            if (key := PhoneticKey.spelling(text)) and key not in keys:
                keys.add(key)
                added.append(
                    LexiconTerm(
                        term_id=new_id("L"),
                        term=text,
                        kind=kind,
                        person_id=SHARED,
                        source="wiki",
                        state="known",
                        hits=0,
                        created_ts=now,
                        last_seen_ts=None,
                    )
                )
        async with self._store.pass_scope(None, None) as scope:
            for term in added:
                await scope.lexicon.upsert_term(term)
                await scope.lexicon.append_revision(
                    LexiconRevision(
                        rev_id=new_id("X"),
                        person_id=SHARED,
                        target_id=term.term_id,
                        op="add_term",
                        author="harvest",
                        model=None,
                        reason="Spelled in the wiki.",
                        evidence=[],
                        confidence=None,
                        run_id=None,
                        ts=now,
                    )
                )
        logger.info("Wiki harvest added {} known terms", len(added))

    def _scan(self) -> list[tuple[str, str]]:
        titles: list[tuple[str, str]] = []
        surnames: list[tuple[str, str]] = []
        tags: list[tuple[str, str]] = []
        for path in self._reader.pages():
            page = self._reader.read(path)
            if page.level == "concept":
                titles.append((page.title, _kind(page.title)))
            for author in (author for author in page.authors if author.strip()):
                surname = author.split(",")[0] if "," in author else author.split()[-1]
                surnames.append((surname.strip(), "name"))
            for tag in page.tags:
                phrase = str(tag).replace("-", " ").strip()
                tags.append((phrase, _kind(phrase)))
        return titles + surnames + tags


def _kind(text: str) -> str:
    return "phrase" if " " in text else "term"
