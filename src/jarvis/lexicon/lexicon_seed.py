import time
from pathlib import Path

import yaml

from jarvis.contracts.records.lexicon_alias import LexiconAlias
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.ids import new_id


class LexiconSeed:
    """The owner's seed file of terms, each with its kind, aliases and blocked spellings.

    Each entry of the YAML list holds `term`, `kind` (`name`, `term` or `phrase`), `aliases` and
    `blocked`. An alias maps a mishearing to the term; a blocked spelling stays as heard.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> tuple[list[LexiconTerm], list[LexiconAlias]]:
        """Returns the seed terms, source `seed` and state `active`, with their aliases.

        Every term and alias carries a new id; aliases are stamped accepted now at confidence 1.
        """
        now = time.time()
        terms: list[LexiconTerm] = []
        aliases: list[LexiconAlias] = []
        for entry in yaml.safe_load(self._path.read_text()):
            term = LexiconTerm(
                term_id=new_id("L"),
                term=entry["term"],
                kind=entry["kind"],
                source="seed",
                state="active",
                hits=0,
                created_ts=now,
                last_seen_ts=None,
            )
            terms.append(term)
            aliases += [
                seed_alias(term.term_id, alias, "active", now)
                for alias in entry.get("aliases") or []
            ]
            aliases += [
                seed_alias(term.term_id, alias, "blocked", now)
                for alias in entry.get("blocked") or []
            ]
        return terms, aliases


def seed_alias(term_id: str, alias: str, state: str, now: float) -> LexiconAlias:
    """Returns alias `alias` of `term_id` in `state`, accepted now at confidence 1."""
    return LexiconAlias(
        alias_id=new_id("AL"),
        term_id=term_id,
        alias=alias,
        state=state,
        confidence=1.0,
        evidence=[],
        n_conversations=0,
        hits=0,
        undone=0,
        created_ts=now,
        accepted_ts=now,
        retired_ts=None,
        retired_reason=None,
    )
