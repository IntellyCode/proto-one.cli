import re
from collections import defaultdict
from collections.abc import Iterator

from loguru import logger
from rapidfuzz.distance import Levenshtein

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.contracts.events.final_transcript import FinalTranscript
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.word import Word
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.lexicon.phonetic_key import PhoneticKey

CLAUSE_END = re.compile(r"[,.;:?!]$")
TAIL = re.compile(r"\W*$")

type Target = tuple[str, str, str]
type Candidate = tuple[float, int, int, str | None, bool]
"""Cost, first word, window size, the term (None for a protected window) and whether an alias
mapped it."""


class LexiconMatcher:
    """Corrects transcripts towards the lexicon's canonical terms.

    `correct_words` reads windows of 1 to `max_window` words that stay inside one clause, and
    `correct` applies it to a final transcript. A window whose spelling key equals a term, a known
    spelling or a blocked form protects its words; one equal to an alias maps to its term at cost
    0; any other window is scored against the terms of its bucket (first sound symbol and key
    length) as `w_spell * spelling distance + w_sound * sound distance`, both normalised
    Levenshtein. A fuzzy match needs both keys of at least `min_chars` letters, a length
    difference of at most max(2, 34 %), the same first sound symbol, a spelling distance of at most
    `max_spelling`, a runner-up at least `margin` costlier, and a cost of at most `threshold`, or
    `common_threshold` when every word of the window is ordinary. Matches apply cheapest first,
    longer windows first at equal cost, without overlap; each replaced window keeps its trailing
    punctuation.

    Each window that reaches scoring logs one DEBUG line with its best term, its scores, its
    threshold, its margin and its verdict.
    """

    def __init__(self, config: LexiconConfig, ordinary: OrdinaryWords) -> None:
        self._config = config
        self._ordinary = ordinary
        self.load([], [], [], [])

    def load(
        self,
        terms: list[str],
        known: list[str],
        aliases: list[tuple[str, str]],
        blocked: list[str],
    ) -> None:
        """Replaces the snapshot.

        Args:
            terms: The spellings that are protected and are fuzzy targets.
            known: The spellings that are protected only.
            aliases: `(heard, term)` pairs, the later pair winning; one whose term is neither a
                term nor known takes no part.
            blocked: The forms that stay as heard.
        """
        targets = list(dict.fromkeys(terms))
        self._exact = {PhoneticKey.spelling(term): term for term in [*known, *targets]}
        spellings = {*known, *targets}
        self._mapped = {
            PhoneticKey.spelling(heard): term for heard, term in aliases if term in spellings
        }
        self._blocked = {PhoneticKey.spelling(heard) for heard in blocked}
        self._buckets: defaultdict[tuple[str, int], list[Target]] = defaultdict(list)
        for term in targets:
            spelling, sound = PhoneticKey.spelling(term), PhoneticKey.sound(term)
            self._buckets[self._bucket(sound), len(spelling)].append((term, spelling, sound))

    def correct(self, final: FinalTranscript) -> FinalTranscript:
        """Returns `final` with `text` corrected and one `Correction` per replaced window.

        `raw_text`, `words` and `tokens` stay as Parakeet produced them. With the lexicon
        disabled, or with nothing to replace, `final` is returned unchanged.
        """
        if not self._config.enabled:
            return final
        text, corrections = self.correct_words(final.words)
        if not corrections:
            return final
        return final.model_copy(update={"text": text, "corrections": corrections})

    def correct_words(self, words: list[Word]) -> tuple[str, list[Correction]]:
        """Returns the corrected text of `words` and one `Correction` per replaced window.

        Each correction's `start` and `end` are its term's offsets in the returned text. With
        the lexicon disabled, or with nothing to replace, the words join as they came.
        """
        if not self._config.enabled:
            return " ".join(word.text for word in words), []
        chosen = {
            start: (cost, size, term, mapped)
            for cost, start, size, term, mapped in self._chosen([word.text for word in words])
            if term is not None
        }
        if not chosen:
            return " ".join(word.text for word in words), []
        texts: list[str] = []
        corrections: list[Correction] = []
        offset = 0
        i = 0
        while i < len(words):
            if i not in chosen:
                texts.append(words[i].text)
                offset += len(words[i].text) + 1
                i += 1
                continue
            cost, size, term, mapped = chosen[i]
            span = words[i : i + size]
            tail = TAIL.search(span[-1].text).group(0)
            raw_span = " ".join(word.text for word in span)
            texts.append(term + tail)
            corrections.append(
                Correction(
                    raw_span=raw_span[: len(raw_span) - len(tail)],
                    term=term,
                    method="alias" if mapped else "fuzzy",
                    cost=round(cost, 3),
                    start_ts=span[0].start_ts,
                    end_ts=span[-1].end_ts,
                    start=offset,
                    end=offset + len(term),
                )
            )
            offset += len(term) + len(tail) + 1
            i += size
        return " ".join(texts), corrections

    def mentions(self, text: str) -> list[str]:
        """Returns the terms and known spellings that windows of `text` spell exactly."""
        mentioned = [
            term
            for _, _, key in self._windows(text.split())
            if (term := self._exact.get(key)) is not None
        ]
        return list(dict.fromkeys(mentioned))

    def _chosen(self, texts: list[str]) -> list[Candidate]:
        candidates = [
            candidate
            for start, size, key in self._windows(texts)
            if (candidate := self._match(texts[start : start + size], start, size, key))
        ]
        taken: set[int] = set()
        chosen = []
        for candidate in sorted(candidates, key=lambda c: (c[0], -c[2])):
            covered = set(range(candidate[1], candidate[1] + candidate[2]))
            if not covered & taken:
                taken |= covered
                chosen.append(candidate)
        return chosen

    def _windows(self, texts: list[str]) -> Iterator[tuple[int, int, str]]:
        for start in range(len(texts)):
            for size in range(1, self._config.max_window + 1):
                span = texts[start : start + size]
                if len(span) < size or any(CLAUSE_END.search(text) for text in span[:-1]):
                    break
                if key := "".join(PhoneticKey.spelling(text) for text in span):
                    yield start, size, key

    def _match(self, span: list[str], start: int, size: int, key: str) -> Candidate | None:
        if key in self._exact or key in self._blocked:
            return -1.0, start, size, None, False
        if (term := self._mapped.get(key)) is not None:
            return 0.0, start, size, term, True
        config = self._config
        if len(key) < config.min_chars:
            return None
        sound = PhoneticKey.sound(key)
        scored = sorted(
            (
                (cost, term, spelling, term_sound)
                for term, spelling, term_sound in self._targets(sound, len(key))
                if (cost := self._cost(key, sound, spelling, term_sound)) is not None
            ),
            key=lambda pair: pair[0],
        )
        if not scored:
            return None
        best, term, spelling, term_sound = scored[0]
        common = all(self._ordinary.contains(text) for text in span)
        threshold = config.common_threshold if common else config.threshold
        margin = scored[1][0] - best if len(scored) > 1 else None
        chosen = best <= threshold and (margin is None or margin >= config.margin)
        logger.debug(
            "Correction candidate: span={!r} best={!r} score={:.3f} spell={:.3f} sound={:.3f} "
            "threshold={:.2f} margin={} chosen={}",
            " ".join(span),
            term,
            best,
            Levenshtein.normalized_distance(key, spelling),
            Levenshtein.normalized_distance(sound, term_sound),
            threshold,
            None if margin is None else round(margin, 3),
            chosen,
        )
        if not chosen:
            return None
        return best, start, size, term, False

    def _targets(self, sound: str, length: int) -> Iterator[Target]:
        low = length - max(2, int(0.34 * length))
        high = max(length + 2, int(length / 0.66))
        for size in range(max(self._config.min_chars, low), high + 1):
            yield from self._buckets.get((self._bucket(sound), size), [])

    def _cost(self, key: str, sound: str, spelling: str, term_sound: str) -> float | None:
        config = self._config
        if abs(len(key) - len(spelling)) > max(2, 0.34 * max(len(key), len(spelling))):
            return None
        distance = Levenshtein.normalized_distance(key, spelling)
        if distance > config.max_spelling:
            return None
        return config.w_spell * distance + config.w_sound * Levenshtein.normalized_distance(
            sound, term_sound
        )

    def _bucket(self, sound: str) -> str:
        return sound[:1] if self._config.same_first_sound else ""
