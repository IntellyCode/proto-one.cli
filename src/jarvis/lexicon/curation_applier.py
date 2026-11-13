from typing import Any

from loguru import logger

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.contracts.records.turn_record import TurnRecord
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.alias_lifecycle import AliasLifecycle
from jarvis.lexicon.curation_decision import CurationDecision
from jarvis.lexicon.curation_state import CurationState
from jarvis.lexicon.heard_turn import HeardTurn
from jarvis.lexicon.phonetic_key import PhoneticKey


class CurationApplier:
    """Keeps a decision whose span was heard and whose spelling is authoritative, then applies it.

    `apply()` checks a decision's span against the turn's heard words and finds the term its
    `meant` spells among the stored terms, the owner's typed runs and the answer's cited terms.
    A span the guard accepts goes to the alias lifecycle as an undo or as support.
    """

    def __init__(
        self,
        state: CurationState,
        lifecycle: AliasLifecycle,
        guard: AliasGuard,
        config: LexiconConfig,
    ) -> None:
        self._state = state
        self._lifecycle = lifecycle
        self._guard = guard
        self._config = config

    def apply(
        self,
        decision: CurationDecision,
        turn: TurnRecord,
        answer: TurnRecord,
        later: list[TurnRecord],
        typed: set[str],
        run_id: str | None,
    ) -> None:
        """Applies one decision to the state when its span and spelling pass every rule."""
        span = decision.raw_span
        size = self._config.alias_max_words
        if PhoneticKey.spelling(span) not in PhoneticKey.windows(HeardTurn.raw(turn), size):
            logger.info("Lexicon decision on turn {} names a span outside it", turn.turn_id)
            logger.debug(
                "Lexicon decision on {!r} names a span outside {}", span, turn.turn_id
            )
            return
        evidence: dict[str, Any] = {
            "turn_id": turn.turn_id,
            "conversation_id": turn.conversation_id,
            "raw_span": span,
            "signal": decision.signal,
            "confidence": decision.confidence,
        }
        if decision.signal == "undo":
            for correction in turn.corrections:
                if PhoneticKey.spelling(correction.raw_span) == PhoneticKey.spelling(span):
                    term = self._state.terms[correction.term_id]
                    self._lifecycle.undo(
                        HeardTurn.speaker(turn), span, term, evidence, "curator", run_id
                    )
            return
        if decision.meant is None:
            return
        meant = decision.meant
        term = self._state.term(meant)
        if term is None and PhoneticKey.spelling(meant) in typed:
            term = self._lifecycle.add_term(meant, "owner_typed", run_id)
        if term is None and self._cited(meant, answer):
            term = self._lifecycle.add_term(meant, "cited", run_id)
        if term is None:
            logger.info("Lexicon decision on turn {} spells no authoritative term", turn.turn_id)
            logger.debug("Lexicon decision {!r} spells no authoritative term", meant)
            return
        if PhoneticKey.spelling(span) == PhoneticKey.spelling(term.term):
            return
        if (reason := self._guard.refuses(span, term, typed)) is not None:
            logger.info("Lexicon alias for {} refused: {}", term.term, reason)
            logger.debug("Lexicon alias {!r} for {} refused", span, term.term)
            return
        if self._typed_after(meant, later):
            evidence = {**evidence, "signal": "owner_corrected"}
        self._lifecycle.support(
            HeardTurn.speaker(turn), span, term, evidence, "curator", run_id, decision.reason
        )

    def _typed_after(self, meant: str, later: list[TurnRecord]) -> bool:
        """Returns whether a typed turn among `later` spells `meant`."""
        key = PhoneticKey.spelling(meant)
        size = self._config.alias_max_words
        return any(
            other.channel == "text" and key in PhoneticKey.windows(other.text, size)
            for other in later
        )

    def _cited(self, meant: str, answer: TurnRecord) -> bool:
        """Returns whether `answer` spells `meant` beside a stored term."""
        size = self._config.alias_max_words
        if PhoneticKey.spelling(meant) not in PhoneticKey.windows(answer.text, size):
            return False
        keys = {
            PhoneticKey.spelling(t.term)
            for t in self._state.terms.values()
            if t.state != "retired"
        }
        return bool(PhoneticKey.windows(meant, size) & keys)
