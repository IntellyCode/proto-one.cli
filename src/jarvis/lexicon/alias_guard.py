from rapidfuzz.distance import Levenshtein

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.config.words_config import WordsConfig
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey


class AliasGuard:
    """The rules a misheard span must pass to become an alias of a canonical term.

    A span is refused when it is a filler, holds more than `alias_max_words` words or fewer than
    `alias_min_letters` letters, is a single ordinary word, lies farther than
    `alias_max_distance` in normalised Levenshtein from its term, spells another active or known
    term, or is a run of words the owner typed. A misheard ordinary word therefore maps to its
    term only inside a phrase alias that carries its context, such as "night uncertainty".
    """

    def __init__(self, config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig) -> None:
        self._config = config
        self._ordinary = ordinary
        self._fillers = set(words.filler)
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
        if any(PhoneticKey.spelling(word) in self._fillers for word in words):
            return "a filler"
        if len(words) > config.alias_max_words:
            return f"longer than {config.alias_max_words} words"
        if len(key) < config.alias_min_letters:
            return f"shorter than {config.alias_min_letters} letters"
        if len(words) == 1 and self._ordinary.contains(alias):
            return "an ordinary word"
        distance = Levenshtein.normalized_distance(key, PhoneticKey.spelling(term.term))
        if distance > config.alias_max_distance:
            return f"{distance:.2f} from {term.term}"
        if self._terms.get(key, term.term_id) != term.term_id:
            return "another term"
        if key in typed_spans:
            return "typed by the owner"
        return None
