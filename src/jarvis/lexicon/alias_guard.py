from rapidfuzz.distance import Levenshtein

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey


class AliasGuard:
    """The rules a misheard span must pass to become an alias of a canonical term.

    A span is refused when it holds more than `alias_max_words` words or fewer than
    `alias_min_letters` letters, is a single ordinary word, lies farther than
    `alias_max_distance` in normalised Levenshtein from its term, spells another active or known
    term, or is a run of words the owner typed. A misheard ordinary word therefore maps to its
    term only inside a phrase alias that carries its context, such as "night uncertainty".

    A single-word span of the term spelled by `name`, the assistant's own name, takes
    `name_max_distance` in place of `alias_max_distance` and accepts spans the owner typed; its
    other rules hold, and a span of several words keeps the rules of every other term.
    """

    def __init__(self, config: LexiconConfig, ordinary: OrdinaryWords, name: str) -> None:
        self._config = config
        self._name = PhoneticKey.spelling(name)
        self._ordinary = ordinary
        self.load([])

    def load(self, terms: list[LexiconTerm]) -> None:
        """Replaces the active and known terms the guard checks spans against."""
        self._terms = {
            PhoneticKey.spelling(term.term): term.term_id
            for term in terms
            if term.state != "retired"
        }

    def refuses(self, alias: str, term: LexiconTerm, typed_spans: set[str]) -> str | None:
        """Returns the reason `alias` cannot map to `term`, or None when it can.

        Args:
            alias: The misheard span.
            term: The canonical term the span maps to.
            typed_spans: The spelling keys of the word runs the owner typed in text turns.
        """
        config = self._config
        words = alias.split()
        key = PhoneticKey.spelling(alias)
        if len(words) > config.alias_max_words:
            return f"longer than {config.alias_max_words} words"
        if len(key) < config.alias_min_letters:
            return f"shorter than {config.alias_min_letters} letters"
        if len(words) == 1 and self._ordinary.contains(alias):
            return "an ordinary word"
        own = len(words) == 1 and PhoneticKey.spelling(term.term) == self._name
        distance = Levenshtein.normalized_distance(key, PhoneticKey.spelling(term.term))
        limit = config.name_max_distance if own else config.alias_max_distance
        if distance > limit:
            return f"{distance:.2f} from {term.term}"
        if self._terms.get(key, term.term_id) != term.term_id:
            return "another term"
        if key in typed_spans and not own:
            return "typed by the owner"
        return None
