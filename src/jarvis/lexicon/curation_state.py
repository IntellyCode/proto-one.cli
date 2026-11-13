import json
import time
from typing import Any

from jarvis.contracts.literals import AliasState
from jarvis.contracts.records.lexicon_alias import LexiconAlias
from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import SHARED, AliasLedger
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore

THROUGH = "lexicon.through_ts"
THROUGH_IDS = "lexicon.through_ids"
ALIAS_STATES: list[AliasState] = ["candidate", "active", "blocked", "retired"]

type Hit = tuple[list[str], list[str], float]


class CurationState:
    """The pass's staged terms, aliases and revisions, committed in one scope.

    `load()` reads the shared terms and every person's aliases, and the guard checks spans
    against those terms. `put_term()`, `put_alias()` and `revise()` stage a change, and
    `commit()` writes every staged row, the pass's hit counts and its watermark keys in one
    transaction.
    """

    def __init__(
        self, store: MemoryStore, ledger: AliasLedger, guard: AliasGuard, model: str
    ) -> None:
        self._store = store
        self._ledger = ledger
        self._guard = guard
        self._model = model
        self._terms: dict[str, LexiconTerm] = {}
        self._aliases: dict[str, LexiconAlias] = {}
        self._changed_terms: set[str] = set()
        self._changed_aliases: set[str] = set()
        self._revisions: list[LexiconRevision] = []

    @property
    def terms(self) -> dict[str, LexiconTerm]:
        """The shared terms of the pass, by term id."""
        return self._terms

    async def load(self) -> None:
        """Reads the shared terms and every person's aliases for the pass."""
        terms = await self._store.lexicon.terms(SHARED, ["known", "active", "retired"])
        self._terms = {term.term_id: term for term in terms}
        aliases = await self._ledger.everyone(ALIAS_STATES)
        self._aliases = {alias.alias_id: alias for alias in aliases}
        self._changed_terms = set()
        self._changed_aliases = set()
        self._revisions = []
        self._guard.load(terms)

    def term(self, text: str) -> LexiconTerm | None:
        """Returns the term whose spelling key equals `text`'s, the exact spelling first."""
        key = PhoneticKey.spelling(text)
        matches = [
            term
            for term in self._terms.values()
            if term.state != "retired" and PhoneticKey.spelling(term.term) == key
        ]
        return next((term for term in matches if term.term == text), None) or next(
            iter(matches), None
        )

    def alias(self, person_id: str, span: str, term: LexiconTerm) -> LexiconAlias | None:
        """Returns `person_id`'s alias of `span` for `term`, matched by spelling key."""
        key = PhoneticKey.spelling(span)
        return next(
            (
                alias
                for alias in self._aliases.values()
                if alias.person_id == person_id
                and alias.term_id == term.term_id
                and PhoneticKey.spelling(alias.alias) == key
            ),
            None,
        )

    def put_term(self, term: LexiconTerm) -> None:
        """Stages `term` for the pass's commit."""
        self._terms[term.term_id] = term
        self._changed_terms.add(term.term_id)

    def put_alias(self, alias: LexiconAlias) -> None:
        """Stages `alias` for the pass's commit."""
        self._aliases[alias.alias_id] = alias
        self._changed_aliases.add(alias.alias_id)

    def revise(
        self,
        person_id: str,
        target_id: str,
        op: str,
        author: str,
        reason: str,
        evidence: list[dict[str, Any]],
        confidence: float | None,
        run_id: str | None,
    ) -> None:
        """Stages one `lexicon_revisions` row for the pass's commit."""
        self._revisions.append(
            LexiconRevision(
                rev_id=new_id("X"),
                person_id=person_id,
                target_id=target_id,
                op=op,
                author=author,
                model=None if run_id is None else self._model,
                reason=reason,
                evidence=evidence,
                confidence=confidence,
                run_id=run_id,
                ts=time.time(),
            )
        )

    async def commit(
        self,
        hits: list[Hit],
        watermark: float | None = None,
        ids: list[str] | None = None,
    ) -> None:
        """Writes the staged rows, the hits and the watermark keys in one transaction.

        Args:
            hits: One `(term_ids, alias_ids, ts)` hit tuple per context turn.
            watermark: The latest start among the pass's context turns, or None for a pass
                that keeps the stored watermark.
            ids: The ids of the context turns that start at `watermark`.
        """
        kv = None
        if watermark is not None:
            kv = {THROUGH: str(watermark), THROUGH_IDS: json.dumps(ids or [])}
        async with self._store.pass_scope(None, None, kv=kv) as scope:
            for term_id in self._changed_terms:
                await scope.lexicon.upsert_term(self._terms[term_id])
            for alias_id in self._changed_aliases:
                await scope.lexicon.upsert_alias(self._aliases[alias_id])
            for revision in self._revisions:
                await scope.lexicon.append_revision(revision)
            for term_ids, alias_ids, ts in hits:
                await scope.lexicon.record_hits(term_ids, alias_ids, ts)
