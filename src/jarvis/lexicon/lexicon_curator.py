import asyncio

from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts.records.turn_record import TurnRecord
from jarvis.ids import new_id
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_ledger import AliasLedger
from jarvis.lexicon.alias_lifecycle import AliasLifecycle
from jarvis.lexicon.curation_applier import CurationApplier
from jarvis.lexicon.curation_query import CurationQuery
from jarvis.lexicon.curation_state import CurationState, Hit
from jarvis.lexicon.heard_turn import HeardTurn
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway

ALREADY_SAID = "You already said so; the reply ends here unless more was asked."
_raw = HeardTurn.raw


class LexiconCurator:
    """Learns aliases from voice turns and applies a speaker's explicit corrections.

    Terms belong to person `shared`; an alias belongs to the person who spoke the turn it comes
    from, the owner for a turn without a person. Each alias and its revisions carry that person.

    `run()` reads the voice user turns from `kv['lexicon.through_ts']` on that have a following
    assistant turn. One Sonnet query at effort low, capped at `curate_budget_usd`, reads each
    turn's full heard text with its speaker, its corrections, Jarvis's answer, the next two user
    turns and the canonical terms as paradigm lines, proposes the misheard spans itself and
    returns a `CurationBatch`. Code
    keeps a decision only when its span is a run of words of the turn's heard text,
    `AliasGuard` passes it, and its `meant` spells a stored term, a phrase the owner typed, or a
    phrase of Jarvis's answer that holds a stored term (stored as source `cited`); every
    spelling the curator keeps comes from one of these. A typed turn spelling `meant` after the
    mishearing in the same conversation counts as `owner_corrected`. A mishearing into an
    ordinary word reaches the lexicon only as a phrase alias bound to its context ("night
    uncertainty" for "Knightian uncertainty").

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
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._matcher = matcher
        self._guard = guard
        self._config = config.lexicon
        ledger = AliasLedger(store)
        self._state = CurationState(store, ledger, guard, config.claude.roles["sleep_light"])
        self._lifecycle = AliasLifecycle(self._state, config.lexicon, ordinary)
        self._query = CurationQuery(
            store,
            gateway,
            prompts,
            owner,
            config,
            matcher,
            (config.paths.data_dir / "run" / "lexicon").resolve(),
        )
        self._applier = CurationApplier(self._state, self._lifecycle, guard, config.lexicon)
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        """Runs one curation pass over the voice turns from the watermark on.

        With no answered turn the pass does nothing; with the `sleep_light` budget spent it
        writes nothing and leaves the watermark in place.
        """
        async with self._lock:
            contexts = await self._query.contexts()
            if not contexts:
                return
            if not await self._gateway.allows("sleep_light"):
                logger.info("Lexicon budget spent; curation waits")
                return
            await self._state.load()
            run_id = new_id("R")
            decisions = await self._query.ask(contexts, run_id)
            typed = await self.typed_spans()
            by_turn = {turn.turn_id: (turn, answer, later) for turn, answer, later in contexts}
            for decision in decisions:
                if decision.turn_id in by_turn:
                    turn, answer, later = by_turn[decision.turn_id]
                    self._applier.apply(decision, turn, answer, later, typed, run_id)
            hits = [self._hits(turn) for turn, _, _ in contexts]
            watermark, ids = self._query.watermark(contexts)
            await self._state.commit(hits, watermark, ids)

    async def correct_now(self, heard: str, meant: str, turn_id: str | None) -> str:
        """Applies a turn speaker's explicit correction that `heard` stands for `meant`.

        `meant` becomes a canonical term with source `correction` when its spelling is new, and
        `heard` becomes an `active` alias of it for the speaker of `turn_id` (the owner without
        a turn or person) at confidence 0.9 once `AliasGuard` passes it.
        With an active or known term as `heard`, the call records an undo of the alias or fuzzy
        correction that turned `meant` into that term. Everything commits in one transaction.

        Returns:
            A short line for the responder.
        """
        async with self._lock:
            await self._state.load()
            turn = None if turn_id is None else await self._store.turns.get(turn_id)
            conversation_id = None if turn is None else turn.conversation_id
            person_id = OWNER if turn is None else HeardTurn.speaker(turn)
            evidence = {
                "turn_id": turn_id,
                "conversation_id": conversation_id,
                "raw_span": heard,
                "signal": "owner_corrected",
                "confidence": 0.9,
            }
            canonical = self._state.term(heard)
            if canonical is not None and self._state.term(meant) is None:
                self._lifecycle.undo(
                    person_id,
                    meant,
                    canonical,
                    {**evidence, "raw_span": meant, "signal": "undo"},
                    "owner",
                )
                await self._state.commit([])
                return f"Noted: {meant} stays as heard. {ALREADY_SAID}"
            term = self._state.term(meant) or self._lifecycle.add_term(meant, "correction")
            reason = self._guard.refuses(heard, term, await self.typed_spans())
            if reason is not None:
                await self._state.commit([])
                return f"{term.term} is saved; {heard} stays as heard, being {reason}."
            self._lifecycle.support(person_id, heard, term, evidence, "owner")
            await self._state.commit([])
            return f"Saved: {heard} now reads as {term.term}. {ALREADY_SAID}"

    async def typed_spans(self) -> set[str]:
        """Returns the spelling keys of the owner's typed word runs.

        A run holds up to `alias_max_words` consecutive words of one text turn.
        """
        turns = await self._store.turns.since(0.0, channel="text", speaker="user")
        size = self._config.alias_max_words
        return {key for turn in turns for key in PhoneticKey.windows(turn.text, size)}

    def _hits(self, turn: TurnRecord) -> Hit:
        term_ids = [correction.term_id for correction in turn.corrections]
        alias_ids = [c.alias_id for c in turn.corrections if c.alias_id is not None]
        for term in self._matcher.mentions(HeardTurn.raw(turn)):
            term_ids.append(term.term_id)
            if term.state == "known":
                self._lifecycle.promote(term)
        return term_ids, alias_ids, turn.t_end
