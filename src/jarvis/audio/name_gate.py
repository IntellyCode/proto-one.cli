from collections.abc import Callable

from loguru import logger

from jarvis.audio.address_classifier import PLACEHOLDER
from jarvis.config.listen_config import ListenConfig
from jarvis.contracts.records.correction import Correction
from jarvis.contracts.records.name_hit import NameHit
from jarvis.contracts.records.token import Token
from jarvis.contracts.records.word import Word
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.phonetic_key import PhoneticKey

SENTENCE_MARKS = ".!?"
WINDOW = 2
TYPED_WORD_S = 0.3

type Span = tuple[str, float, float, float]
type NameWindow = tuple[int, int]


class NameGate:
    """Finds the owner's name in a partial transcript through the lexicon.

    `match` rebuilds the partial's words from its tokens by their leading spaces and corrects
    them with `LexiconMatcher.correct_words`. The corrected words hold the name when a one- or
    two-word window spells it, ignoring case and punctuation, or when a correction replaced a
    window with it. A hit keeps a window whose every token confidence is at least
    `name_confidence` that also addresses the assistant. With `addressing` given, the words in
    view, each name window replaced by `PLACEHOLDER`, go to `addressing`, which judges whether
    they speak to the assistant (the address classifier). Without it the punctuation judges: in
    `general` wake mode a comma directly follows the name, or a sentence mark directly follows it
    and a comma or a sentence mark directly precedes it; in `strict` wake mode a comma directly
    follows it. Its
    sentence starts at the first word after a sentence mark or
    `sentence_gap_ms` of silence, walking back at most `wake_back_s`, and its kept audio starts
    `wake_preroll_ms` earlier. Each match that finds the name logs one INFO line with the
    punctuation before and after it, the deciding pass and the decision, and one line with the
    words, at INFO for the streaming and batch passes and at DEBUG for a typed line. `match_new`
    searches a growing partial from the first token of the previous search's last word, with
    `wake_back_s` of earlier tokens as context, judges a name once a word or a punctuation mark
    follows it, and judges each name window once; `reset` starts
    again for a new muted segment. `addresses` reads a typed line by the same rule.
    """

    def __init__(
        self,
        config: ListenConfig,
        lexicon: LexiconMatcher,
        addressing: Callable[[str], bool] | None = None,
    ):
        self._lexicon = lexicon
        self._addressing = addressing
        self._name = PhoneticKey.spelling(config.name)
        self._wake = config.wake
        self._confidence = config.name_confidence
        self._gap_s = config.sentence_gap_ms / 1000.0
        self._preroll_s = config.wake_preroll_ms / 1000.0
        self._back_s = config.wake_back_s
        self._searched = 0
        self._judged_ts: float | None = None

    def set_addressing(self, addressing: Callable[[str], bool] | None) -> None:
        """Switches the judge between the address classifier and the punctuation rule."""
        self._addressing = addressing

    def reset(self):
        """Returns the searched position to the start of a muted segment."""
        self._searched = 0
        self._judged_ts = None

    def match_new(
        self, tokens: list[Token], source: str = "streaming"
    ) -> NameHit | None:
        """Searches a growing partial from the first token of the previous search's last word.

        The search takes `wake_back_s` of earlier tokens as context, so the punctuation before
        the name and the sentence start read as in `match`. A name whose last word ends the
        partial with a letter waits for the next partial; every other name window is judged
        once per segment.
        """
        if len(tokens) < self._searched:
            self.reset()
        if not tokens:
            return None
        resume = min(self._searched, len(tokens) - 1)
        floor_ts = tokens[resume].start_ts - self._back_s
        start = resume
        while start > 0 and tokens[start - 1].start_ts >= floor_ts:
            start -= 1
        self._searched = _last_word_start(tokens)
        hit, judged_ts = self._judge(
            tokens[start:], source, self._judged_ts, settled_only=True
        )
        if judged_ts is not None:
            self._judged_ts = judged_ts
        return hit

    def match(
        self, tokens: list[Token], source: str = "streaming"
    ) -> NameHit | None:
        """Returns the first name hit in `tokens`, or None when the name is absent.

        `source` names the pass that produced the tokens, `streaming` or `batch`, in the log.
        """
        return self._judge(tokens, source, None, settled_only=False)[0]

    def addresses(self, text: str) -> bool:
        """Returns whether the typed line `text` addresses the name.

        Each word of `text` becomes one token of confidence 1.0 and `TYPED_WORD_S` seconds.
        """
        typed = [
            Token(
                text=f" {word}",
                start_ts=index * TYPED_WORD_S,
                end_ts=(index + 1) * TYPED_WORD_S,
                confidence=1.0,
            )
            for index, word in enumerate(text.split())
        ]
        return bool(typed) and self.match(typed, "typed") is not None

    def _judge(
        self,
        tokens: list[Token],
        source: str,
        judged_ts: float | None,
        settled_only: bool,
    ) -> tuple[NameHit | None, float | None]:
        """Returns the first waking hit in `tokens` and the end of the last window judged.

        Windows ending at or before `judged_ts` are skipped. With `settled_only`, a window whose
        last word is the last word of `tokens` and ends with a letter or digit waits.
        """
        spans = _spans(tokens)
        words = [Word(text=text, start_ts=start, end_ts=end) for text, start, end, _ in spans]
        corrected, corrections = self._lexicon.correct_words(words)
        if self._name not in PhoneticKey.windows(corrected, WINDOW):
            return None, None
        windows = [
            (start, size)
            for start, size in self._windows(spans, corrections)
            if (judged_ts is None or spans[start + size - 1][2] > judged_ts)
            and not (
                settled_only
                and start + size == len(spans)
                and spans[-1][0][-1:].isalnum()
            )
        ]
        for start, size in windows:
            window = spans[start : start + size]
            if any(span[3] < self._confidence for span in window):
                continue
            if not self._addresses(spans, start, size, windows):
                continue
            _log_decision(source, spans, start, size, woke=True)
            return self._hit(spans, start, window), window[-1][2]
        if not windows:
            return None, None
        _log_decision(source, spans, *windows[0], woke=False)
        return None, max(spans[start + size - 1][2] for start, size in windows)

    def _addresses(
        self, spans: list[Span], start: int, size: int, windows: list[NameWindow]
    ) -> bool:
        if self._addressing is None:
            return _vocative(spans, start, size, self._wake)
        words = [span[0] for span in spans]
        for first, count in sorted(windows, reverse=True):
            last = words[first + count - 1]
            mark = last[len(last.rstrip(".,!?;:")) :]
            words[first : first + count] = [PLACEHOLDER + mark]
        return self._addressing(" ".join(words))

    def _windows(self, spans: list[Span], corrections: list[Correction]) -> list[NameWindow]:
        found: list[NameWindow] = []
        for correction in corrections:
            if PhoneticKey.spelling(correction.term) != self._name:
                continue
            first = _index(spans, correction.start_ts, 1)
            last = _index(spans, correction.end_ts, 2)
            if first is not None and last is not None:
                found.append((first, last - first + 1))
        found += _exact(spans, self._name)
        return sorted(set(found))

    def _hit(self, spans: list[Span], start: int, window: list[Span]) -> NameHit:
        sentence_start_ts = self._sentence_start(spans, start)
        return NameHit(
            token=" ".join(span[0] for span in window),
            start_ts=window[0][1],
            end_ts=window[-1][2],
            sentence_start_ts=sentence_start_ts,
            keep_start_ts=sentence_start_ts - self._preroll_s,
            confidence=min(span[3] for span in window),
        )

    def _sentence_start(self, spans: list[Span], start: int) -> float:
        floor = max(spans[0][1], spans[start][1] - self._back_s)
        sentence_start_ts = spans[start][1]
        for i in range(start, 0, -1):
            previous = spans[i - 1]
            if previous[0].rstrip()[-1:] in SENTENCE_MARKS:
                break
            if spans[i][1] - previous[2] >= self._gap_s:
                break
            sentence_start_ts = max(previous[1], floor)
            if sentence_start_ts == floor:
                break
        return sentence_start_ts


def _marks(spans: list[Span], start: int, size: int) -> tuple[str, str]:
    before = spans[start - 1][0][-1:] if start else "."
    return before, spans[start + size - 1][0][-1:]


def _log_decision(source: str, spans: list[Span], start: int, size: int, woke: bool):
    before, after = _marks(spans, start, size)
    logger.info(
        "wake decision ({}): name found, before={!r} after={!r} woke={}",
        source,
        before,
        after,
        woke,
    )
    log = logger.debug if source == "typed" else logger.info
    log("wake words ({}): {}", source, " ".join(span[0] for span in spans))


def _vocative(spans: list[Span], start: int, size: int, wake: str) -> bool:
    before, after = _marks(spans, start, size)
    if after == ",":
        return True
    if wake == "strict":
        return False
    return after in SENTENCE_MARKS and (before == "," or before in SENTENCE_MARKS)


def _exact(spans: list[Span], name: str) -> list[NameWindow]:
    windows: list[NameWindow] = []
    for start in range(len(spans)):
        for size in range(1, WINDOW + 1):
            window = spans[start : start + size]
            if len(window) < size:
                break
            key = "".join(PhoneticKey.spelling(span[0]) for span in window)
            if key == name:
                windows.append((start, size))
    return windows


def _index(spans: list[Span], ts: float, field: int) -> int | None:
    return next((i for i, span in enumerate(spans) if span[field] == ts), None)


def _spans(tokens: list[Token]) -> list[Span]:
    groups: list[list[Token]] = []
    for token in tokens:
        if not token.text.strip():
            continue
        if groups and not (token.text.startswith(" ") and _has_letters(token)):
            groups[-1].append(token)
        else:
            groups.append([token])
    spans: list[Span] = []
    for group in groups:
        letters = [token for token in group if _has_letters(token)]
        if not letters:
            continue
        spans.append(
            (
                "".join(token.text for token in group).strip(),
                group[0].start_ts,
                letters[-1].end_ts,
                min(token.confidence for token in group),
            )
        )
    return spans


def _has_letters(token: Token) -> bool:
    return any(character.isalnum() for character in token.text)


def _last_word_start(tokens: list[Token]) -> int:
    """Returns the index of the first token of the last word, grouped as `_spans` groups."""
    for index in range(len(tokens) - 1, 0, -1):
        token = tokens[index]
        if token.text.startswith(" ") and _has_letters(token):
            return index
    return 0
