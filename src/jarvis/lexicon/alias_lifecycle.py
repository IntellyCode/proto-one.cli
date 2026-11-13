import time
from typing import Any

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.contracts.records.lexicon_alias import LexiconAlias
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id
from jarvis.lexicon.curation_state import SHARED, CurationState
from jarvis.lexicon.ordinary_words import OrdinaryWords


class AliasLifecycle:
    """The alias state rules: support, acceptance, undo, promotion and term creation.

    `support()` stages the evidence of one mishearing and turns its alias `active` when the
    evidence reaches the acceptance rule, an owner signal arrives, or the alias comes from the
    owner. `undo()` counts an undo against an alias and retires or blocks it once
    `retire_undos` is reached. `promote()` turns a known term `active` under `max_active`, and
    `add_term()` creates a canonical term in the state it earns.
    """

    def __init__(
        self, state: CurationState, config: LexiconConfig, ordinary: OrdinaryWords
    ) -> None:
        self._state = state
        self._config = config
        self._ordinary = ordinary

    def support(
        self,
        person_id: str,
        span: str,
        term: LexiconTerm,
        evidence: dict[str, Any],
        author: str,
        run_id: str | None = None,
        reason: str = "Owner's correction.",
    ) -> None:
        """Stages the evidence of one mishearing and accepts its alias when it earns it."""
        now = time.time()
        alias = self._state.alias(person_id, span, term)
        if alias is not None and alias.state in ("blocked", "retired") and author != "owner":
            return
        if alias is None:
            alias = self._new_alias(person_id, span, term, evidence, now)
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
        self._state.put_alias(alias)
        confidence = evidence["confidence"]
        self._state.revise(
            person_id,
            alias.alias_id,
            op,
            author,
            reason,
            [evidence],
            confidence,
            run_id,
        )
        if alias.state != "active" and (
            evidence["signal"] in ("owner_corrected", "owner_repeated") or len(strong) >= needed
        ):
            self._state.put_alias(
                alias.model_copy(
                    update={
                        "state": "active",
                        "accepted_ts": now,
                        "retired_ts": None,
                        "retired_reason": None,
                    }
                )
            )
            self._state.revise(
                person_id, alias.alias_id, "accept_alias", author, reason, [evidence], None, run_id
            )
            self.promote(term, run_id)

    def undo(
        self,
        person_id: str,
        span: str,
        term: LexiconTerm,
        evidence: dict[str, Any],
        author: str,
        run_id: str | None = None,
    ) -> None:
        """Stages one undo of `span`, blocking a fuzzy alias or retiring an active one."""
        alias = self._state.alias(person_id, span, term)
        fuzzy = alias is None or alias.state != "active"
        if alias is None:
            alias = self._new_alias(person_id, span, term, evidence, time.time())
        alias = alias.model_copy(
            update={"evidence": [*alias.evidence, evidence], "undone": alias.undone + 1}
        )
        reason = f"{span} was meant as heard."
        self._state.put_alias(alias)
        self._state.revise(
            person_id, alias.alias_id, "undo", author, reason, [evidence], None, run_id
        )
        if alias.undone < self._config.retire_undos:
            return
        state, op = ("blocked", "block_alias") if fuzzy else ("retired", "retire_alias")
        self._state.put_alias(
            alias.model_copy(
                update={"state": state, "retired_ts": time.time(), "retired_reason": reason}
            )
        )
        self._state.revise(person_id, alias.alias_id, op, author, reason, [evidence], None, run_id)

    def promote(self, term: LexiconTerm, run_id: str | None = None) -> None:
        """Turns `term` `active` while fewer than `max_active` terms are active.

        A term made only of ordinary words stays `known`.
        """
        term = self._state.terms[term.term_id]
        active = sum(1 for other in self._state.terms.values() if other.state == "active")
        if (
            term.state != "known"
            or active >= self._config.max_active
            or all(self._ordinary.contains(word) for word in term.term.split())
        ):
            return
        self._state.put_term(term.model_copy(update={"state": "active"}))
        self._state.revise(
            SHARED,
            term.term_id,
            "promote",
            "curator",
            "The household uses it.",
            [],
            None,
            run_id,
        )

    def add_term(self, text: str, source: str, run_id: str | None = None) -> LexiconTerm:
        """Stages a canonical term holding `text` in the state its source earns.

        Returns:
            The staged term.
        """
        active = sum(1 for other in self._state.terms.values() if other.state == "active")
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
        self._state.put_term(term)
        author = "owner" if source == "correction" else "curator"
        reason = f"Spelled by {source}."
        self._state.revise(SHARED, term.term_id, "add_term", author, reason, [], None, run_id)
        return term

    def _new_alias(
        self,
        person_id: str,
        span: str,
        term: LexiconTerm,
        evidence: dict[str, Any],
        now: float,
    ) -> LexiconAlias:
        """Returns a new candidate alias of `term` for `span`, carrying `evidence`'s confidence."""
        return LexiconAlias(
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
