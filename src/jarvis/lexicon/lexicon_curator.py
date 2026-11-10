import asyncio
import time
from typing import Any

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts.literals import AliasState
from jarvis.contracts.records.lexicon_alias import LexiconAlias
from jarvis.contracts.records.lexicon_revision import LexiconRevision
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.contracts.records.turn_record import TurnRecord
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.lexicon.curation_batch import CurationBatch
from jarvis.lexicon.curation_decision import CurationDecision
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore
from jarvis.people.display import display
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply

OWNER = "owner"
SHARED = "shared"
THROUGH = "lexicon.through_ts"
ALIAS_STATES: list[AliasState] = ["candidate", "active", "blocked", "retired"]

type Context = tuple[TurnRecord, TurnRecord, list[TurnRecord]]


class LexiconCurator:
    """Learns aliases from voice turns and applies a speaker's explicit corrections.

    Terms belong to person `shared`; an alias belongs to the person who spoke the turn it comes
    from, the owner for a turn without a person. Each alias and its revisions carry that person.

    `run()` reads the voice user turns after `kv['lexicon.through_ts']` that have a following
    assistant turn. One Sonnet query at effort low, capped at `curate_budget_usd`, reads each
    turn's full heard text with its speaker, its corrections, Jarvis's answer, the next two user
    turns and the canonical terms as paradigm lines, proposes the misheard spans itself and
    returns a `CurationBatch`. Code
    keeps a decision only when its span is a run of words of the turn's heard text,
    `AliasGuard` passes it, and its `meant` spells a stored term, a phrase the owner typed, or a
    phrase of Jarvis's answer that holds a stored term (stored as source `cited`); the curator
    never invents a spelling. A typed turn spelling `meant` after the mishearing in the same
    conversation counts as `owner_corrected`. A mishearing into an ordinary word reaches the
    lexicon only as a phrase alias bound to its context ("night uncertainty" for "Knightian
    uncertainty").

    An alias starts as `candidate` and turns `active` once its evidence comes from
    `accept_conversations` distinct conversations at `accept_confidence` or more, one more
    conversation for a phrase made only of ordinary words, or at once on an `owner_corrected`
    or `owner_repeated` signal. An undo of an alias counts against it and `retire_undos` undos
    retire it; undos of a fuzzy correction count on the span's alias row, which `retire_undos`
    undos block, so the span is protected from then on. A known term with a word outside the
    ordinary set turns `active` when the owner says it or an alias of it is accepted, while fewer
    than `max_active` terms are active. Every change is a `lexicon_revisions` row; terms, aliases,
    revisions, hit counts and the watermark commit in one pass.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        owner: OwnerName,
        config: JarvisConfig,
        matcher: LexiconMatcher,
        guard: AliasGuard,
        ordinary: OrdinaryWords,
    ):
        self._store = store
        self._owner = owner
        self._ledger = AliasLedger(store)
        self._gateway = gateway
        self._prompts = prompts
        self._config = config.lexicon
        self._model = config.claude.roles["sleep_light"]
        self._cwd = (config.paths.data_dir / "run" / "lexicon").resolve()
        self._matcher = matcher
        self._guard = guard
        self._ordinary = ordinary
        self._lock = asyncio.Lock()

    async def run(self):
        """Runs one curation pass over the voice turns after the watermark.

        With no answered turn the pass does nothing; with the `sleep_light` budget spent it
        writes nothing and leaves the watermark in place.
        """
        async with self._lock:
            through = float(await self._store.kv.get(THROUGH) or 0.0)
            contexts = await self._contexts(await self._store.turns.since(through))
            if not contexts:
                return
            if not await self._gateway.allows("sleep_light"):
                logger.info("Lexicon budget spent; curation waits")
                return
            await self._begin()
            run_id = new_id("R")
            decisions = await self._ask(contexts, run_id)
            typed = await self.typed_spans()
            by_turn = {turn.turn_id: (turn, answer, later) for turn, answer, later in contexts}
            for decision in decisions:
                if decision.turn_id in by_turn:
                    turn, answer, later = by_turn[decision.turn_id]
                    self._decide(decision, turn, answer, later, typed, run_id)
            hits = [self._hits(turn) for turn, _, _ in contexts]
            watermark = max(turn.t_start for turn, _, _ in contexts)
            await self._commit(hits, {THROUGH: str(watermark)})

    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str:
        """Applies the explicit correction "I said `meant`, not `heard`" of a turn's speaker.

        `meant` becomes a canonical term with source `correction` when its spelling is new, and
        `heard` becomes an `active` alias of it for the speaker of `turn_id` (the owner without
        a turn or person) at confidence 0.9 once `AliasGuard` passes it.
        With an active or known term as `heard`, the call records an undo of the alias or fuzzy
        correction that turned `meant` into that term. Everything commits in one transaction.

        Returns:
            A short line for the responder.
        """
        async with self._lock:
            await self._begin()
            turn = None if turn_id is None else await self._store.turns.get(turn_id)
            conversation_id = None if turn is None else turn.conversation_id
            person_id = OWNER if turn is None else _speaker(turn)
            evidence = {
                "turn_id": turn_id,
                "conversation_id": conversation_id,
                "raw_span": heard,
                "signal": "owner_corrected",
                "confidence": 0.9,
            }
            canonical = self._term(heard)
            if canonical is not None and self._term(meant) is None:
                self._undo(
                    person_id,
                    meant,
                    canonical,
                    {**evidence, "raw_span": meant, "signal": "undo"},
                    "owner",
                )
                await self._commit([], None)
                return f"Noted: {meant} stays as heard."
            term = self._term(meant) or self._add_term(meant, "correction")
            reason = self._guard.refuses(heard, term, await self.typed_spans())
            if reason is not None:
                await self._commit([], None)
                return f"{term.term} is saved; {heard} stays as heard, being {reason}."
            self._support(person_id, heard, term, evidence, "owner")
            await self._commit([], None)
            return f"Saved: {heard} now reads as {term.term}."

    async def typed_spans(self) -> set[str]:
        """Returns the spelling keys of the owner's typed word runs.

        A run holds up to `alias_max_words` consecutive words of one text turn.
        """
        turns = await self._store.turns.since(0.0, channel="text", speaker="user")
        size = self._config.alias_max_words
        return {key for turn in turns for key in PhoneticKey.windows(turn.text, size)}

    async def _contexts(self, turns: list[TurnRecord]) -> list[Context]:
        ids = {turn.turn_id for turn in turns}
        contexts: list[Context] = []
        for conversation_id in dict.fromkeys(turn.conversation_id for turn in turns):
            conversation = await self._store.turns.conversation(conversation_id)
            for i, turn in enumerate(conversation):
                later = conversation[i + 1 :]
                answer = next((other for other in later if other.speaker == "assistant"), None)
                if turn.turn_id in ids and answer is not None:
                    users = [other for other in later if other.speaker == "user"]
                    contexts.append((turn, answer, users[:2]))
        return contexts

    async def _ask(self, contexts: list[Context], run_id: str) -> list[CurationDecision]:
        names = {
            person.person_id: f"[Person: {person.name}]" if person.name else f"[{display(person)}]"
            for person in await self._store.persons.persons()
        }
        names[OWNER] = f"[Person: {self._owner.label}]"
        text, _ = await self._gateway.ask_once(
            "sleep_light",
            self._prompt(contexts, names),
            self._prompts.file("lexicon_curate"),
            self._cwd,
            self._config.curate_budget_usd,
            effort="low",
            job_id=run_id,
        )
        return JsonReply.parse(text, CurationBatch).decisions

    def _prompt(self, contexts: list[Context], names: dict[str, str]) -> str:
        cited = {
            term.term_id: term
            for _, answer, _ in contexts
            for term in self._matcher.mentions(answer.text)
        }
        candidates = [term for term in self._terms.values() if term.state == "active"]
        candidates += [term for term in cited.values() if term.state == "known"]
        blocks = []
        for turn, answer, later in contexts:
            applied = "; ".join(
                f"{correction.raw_span} -> {correction.term} ({correction.method})"
                for correction in turn.corrections
            )
            lines = [
                f"[Context]: turn {turn.turn_id} of conversation {turn.conversation_id}; "
                f"corrections applied: {applied or 'none'}; corrected text: {turn.text}",
                f"{names[_speaker(turn)]}: {_raw(turn)}",
                f"[Said aloud]: {answer.text}",
            ]
            lines += [f"{names[_speaker(other)]}: {other.text}" for other in later]
            blocks.append("\n".join(lines))
        terms = ", ".join(sorted(term.term for term in candidates))
        return f"[Context]: canonical terms: {terms}\n\n" + "\n\n".join(blocks)

    def _decide(
        self,
        decision: CurationDecision,
        turn: TurnRecord,
        answer: TurnRecord,
        later: list[TurnRecord],
        typed: set[str],
        run_id: str | None,
    ):
        span = decision.raw_span
        size = self._config.alias_max_words
        if PhoneticKey.spelling(span) not in PhoneticKey.windows(_raw(turn), size):
            logger.info("Lexicon decision on {!r} names a span outside {}", span, turn.turn_id)
            return
        evidence = {
            "turn_id": turn.turn_id,
            "conversation_id": turn.conversation_id,
            "raw_span": span,
            "signal": decision.signal,
            "confidence": decision.confidence,
        }
        if decision.signal == "undo":
            for correction in turn.corrections:
                if PhoneticKey.spelling(correction.raw_span) == PhoneticKey.spelling(span):
                    term = self._terms[correction.term_id]
                    self._undo(_speaker(turn), span, term, evidence, "curator", run_id)
            return
        if decision.meant is None:
            return
        meant = decision.meant
        term = self._term(meant)
        if term is None and PhoneticKey.spelling(meant) in typed:
            term = self._add_term(meant, "owner_typed", run_id)
        if term is None and self._cited(meant, answer):
            term = self._add_term(meant, "cited", run_id)
        if term is None:
            logger.info("Lexicon decision {!r} spells no authoritative term", meant)
            return
        if PhoneticKey.spelling(span) == PhoneticKey.spelling(term.term):
            return
        if (reason := self._guard.refuses(span, term, typed)) is not None:
            logger.info("Lexicon alias {!r} for {} refused: {}", span, term.term, reason)
            return
        if self._typed_after(meant, later):
            evidence = {**evidence, "signal": "owner_corrected"}
        self._support(_speaker(turn), span, term, evidence, "curator", run_id, decision.reason)

    def _typed_after(self, meant: str, later: list[TurnRecord]) -> bool:
        """Returns whether a typed turn among `later` spells `meant`."""
        key = PhoneticKey.spelling(meant)
        size = self._config.alias_max_words
        return any(
            other.channel == "text" and key in PhoneticKey.windows(other.text, size)
            for other in later
        )

    def _cited(self, meant: str, answer: TurnRecord) -> bool:
        size = self._config.alias_max_words
        if PhoneticKey.spelling(meant) not in PhoneticKey.windows(answer.text, size):
            return False
        keys = {PhoneticKey.spelling(t.term) for t in self._terms.values() if t.state != "retired"}
        return bool(PhoneticKey.windows(meant, size) & keys)

    def _support(
        self,
        person_id: str,
        span: str,
        term: LexiconTerm,
        evidence: dict[str, Any],
        author: str,
        run_id: str | None = None,
        reason: str = "Owner's correction.",
    ):
        now = time.time()
        alias = self._alias(person_id, span, term)
        if alias is not None and alias.state in ("blocked", "retired") and author != "owner":
            return
        if alias is None:
            alias = LexiconAlias(
                alias_id=new_id("AL"),
                term_id=term.term_id,
                person_id=person_id,
                alias=span,
                state="candidate",
                confidence=evidence["confidence"],
                evidence=[],
                n_conversations=0,
                hits=0,
                undone=0,
                created_ts=now,
                accepted_ts=None,
                retired_ts=None,
                retired_reason=None,
            )
            op = "propose_alias"
        else:
            op = "support_alias"
        items = [*alias.evidence, evidence]
        support = [item for item in items if item["signal"] != "undo"]
        strong = {
            item["conversation_id"]
            for item in support
            if item["confidence"] >= self._config.accept_confidence
        }
        needed = self._config.accept_conversations
        if len(span.split()) > 1 and all(self._ordinary.contains(word) for word in span.split()):
            needed += 1
        alias = alias.model_copy(
            update={
                "evidence": items,
                "confidence": max(alias.confidence, evidence["confidence"]),
                "n_conversations": len({item["conversation_id"] for item in support}),
            }
        )
        self._put_alias(alias)
        confidence = evidence["confidence"]
        self._revise(person_id, alias.alias_id, op, author, reason, [evidence], confidence, run_id)
        if alias.state != "active" and (
            evidence["signal"] in ("owner_corrected", "owner_repeated") or len(strong) >= needed
        ):
            self._put_alias(
                alias.model_copy(
                    update={
                        "state": "active",
                        "accepted_ts": now,
                        "retired_ts": None,
                        "retired_reason": None,
                    }
                )
            )
            self._revise(
                person_id, alias.alias_id, "accept_alias", author, reason, [evidence], None, run_id
            )
            self._promote(term, run_id)

    def _undo(
        self,
        person_id: str,
        span: str,
        term: LexiconTerm,
        evidence: dict[str, Any],
        author: str,
        run_id: str | None = None,
    ):
        alias = self._alias(person_id, span, term)
        fuzzy = alias is None or alias.state != "active"
        if alias is None:
            alias = LexiconAlias(
                alias_id=new_id("AL"),
                term_id=term.term_id,
                person_id=person_id,
                alias=span,
                state="candidate",
                confidence=evidence["confidence"],
                evidence=[],
                n_conversations=0,
                hits=0,
                undone=0,
                created_ts=time.time(),
                accepted_ts=None,
                retired_ts=None,
                retired_reason=None,
            )
        alias = alias.model_copy(
            update={"evidence": [*alias.evidence, evidence], "undone": alias.undone + 1}
        )
        reason = f"{span} was meant as heard."
        self._put_alias(alias)
        self._revise(person_id, alias.alias_id, "undo", author, reason, [evidence], None, run_id)
        if alias.undone < self._config.retire_undos:
            return
        state, op = ("blocked", "block_alias") if fuzzy else ("retired", "retire_alias")
        self._put_alias(
            alias.model_copy(
                update={"state": state, "retired_ts": time.time(), "retired_reason": reason}
            )
        )
        self._revise(person_id, alias.alias_id, op, author, reason, [evidence], None, run_id)

    def _hits(self, turn: TurnRecord) -> tuple[list[str], list[str], float]:
        term_ids = [correction.term_id for correction in turn.corrections]
        alias_ids = [c.alias_id for c in turn.corrections if c.alias_id is not None]
        for term in self._matcher.mentions(_raw(turn)):
            term_ids.append(term.term_id)
            if term.state == "known":
                self._promote(term)
        return term_ids, alias_ids, turn.t_end

    def _promote(self, term: LexiconTerm, run_id: str | None = None):
        term = self._terms[term.term_id]
        active = sum(1 for other in self._terms.values() if other.state == "active")
        if (
            term.state != "known"
            or active >= self._config.max_active
            or all(self._ordinary.contains(word) for word in term.term.split())
        ):
            return
        self._put_term(term.model_copy(update={"state": "active"}))
        self._revise(
            SHARED, term.term_id, "promote", "curator", "The household uses it.", [], None, run_id
        )

    def _add_term(self, text: str, source: str, run_id: str | None = None) -> LexiconTerm:
        active = sum(1 for other in self._terms.values() if other.state == "active")
        term = LexiconTerm(
            term_id=new_id("L"),
            person_id=SHARED,
            term=text,
            kind="phrase" if " " in text else "term",
            source=source,
            state="active" if active < self._config.max_active else "known",
            hits=0,
            created_ts=time.time(),
            last_seen_ts=None,
        )
        self._put_term(term)
        author = "owner" if source == "correction" else "curator"
        reason = f"Spelled by {source}."
        self._revise(SHARED, term.term_id, "add_term", author, reason, [], None, run_id)
        return term

    def _term(self, text: str) -> LexiconTerm | None:
        key = PhoneticKey.spelling(text)
        matches = [
            term
            for term in self._terms.values()
            if term.state != "retired" and PhoneticKey.spelling(term.term) == key
        ]
        return next((term for term in matches if term.term == text), None) or next(
            iter(matches), None
        )

    def _alias(self, person_id: str, span: str, term: LexiconTerm) -> LexiconAlias | None:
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

    def _revise(
        self,
        person_id: str,
        target_id: str,
        op: str,
        author: str,
        reason: str,
        evidence: list[dict[str, Any]],
        confidence: float | None,
        run_id: str | None,
    ):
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

    def _put_term(self, term: LexiconTerm):
        self._terms[term.term_id] = term
        self._changed_terms.add(term.term_id)

    def _put_alias(self, alias: LexiconAlias):
        self._aliases[alias.alias_id] = alias
        self._changed_aliases.add(alias.alias_id)

    async def _begin(self):
        lexicon = self._store.lexicon
        terms = await lexicon.terms(SHARED, ["known", "active", "retired"])
        self._terms = {term.term_id: term for term in terms}
        aliases = await self._ledger.everyone(ALIAS_STATES)
        self._aliases = {alias.alias_id: alias for alias in aliases}
        self._changed_terms: set[str] = set()
        self._changed_aliases: set[str] = set()
        self._revisions: list[LexiconRevision] = []
        self._guard.load(terms)

    async def _commit(
        self, hits: list[tuple[list[str], list[str], float]], kv: dict[str, str] | None
    ):
        async with self._store.pass_scope(None, None, kv=kv) as scope:
            for term_id in self._changed_terms:
                await scope.lexicon.upsert_term(self._terms[term_id])
            for alias_id in self._changed_aliases:
                await scope.lexicon.upsert_alias(self._aliases[alias_id])
            for revision in self._revisions:
                await scope.lexicon.append_revision(revision)
            for term_ids, alias_ids, ts in hits:
                await scope.lexicon.record_hits(term_ids, alias_ids, ts)


def _raw(turn: TurnRecord) -> str:
    return turn.raw_text or turn.text


def _speaker(turn: TurnRecord) -> str:
    return turn.person_id or OWNER
