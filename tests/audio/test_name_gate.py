import json
from pathlib import Path

import pytest

from jarvis.audio.name_gate import NameGate
from jarvis.config import JarvisConfig
from jarvis.config.listen_config import ListenConfig
from jarvis.contracts import Token
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.lexicon_seed import LexiconSeed
from jarvis.lexicon.ordinary_words import VOCABULARY, OrdinaryWords
from tests.lexicon.samples import alias
from tests.turns.fakes import tokens

ROOT = Path(__file__).parents[2]
PIECES = ["<unk>", "▁the", "▁um", "▁uh", "▁jar", "▁is", "▁empty", "▁full"]


@pytest.fixture(scope="session")
def config() -> JarvisConfig:
    return JarvisConfig.load(ROOT / "config" / "jarvis.yaml")


@pytest.fixture(scope="session")
def ordinary(tmp_path_factory: pytest.TempPathFactory) -> OrdinaryWords:
    models = tmp_path_factory.mktemp("models")
    (models / VOCABULARY).parent.mkdir(parents=True)
    (models / VOCABULARY).write_text(json.dumps({"joint": {"vocabulary": PIECES}}))
    return OrdinaryWords(models)


@pytest.fixture
def lexicon(config: JarvisConfig, ordinary: OrdinaryWords) -> LexiconMatcher:
    terms, aliases = LexiconSeed(config.lexicon.seed).load()
    matcher = LexiconMatcher(config.lexicon, ordinary)
    matcher.load(terms, aliases)
    return matcher


@pytest.fixture
def listen(config: JarvisConfig) -> ListenConfig:
    return config.listen


class Judge:
    """Stands in for the address classifier: records each text and answers `verdict`."""

    def __init__(self, verdict: bool = True):
        self.verdict = verdict
        self.texts: list[str] = []

    def __call__(self, text: str) -> bool:
        """Records `text` and returns the verdict."""
        self.texts.append(text)
        return self.verdict


@pytest.fixture
def judge() -> Judge:
    return Judge()


@pytest.fixture
def gate(listen: ListenConfig, lexicon: LexiconMatcher, judge: Judge) -> NameGate:
    return NameGate(listen, lexicon, judge)


def confidence(items: list[Token], value: float) -> list[Token]:
    """Returns `items` with every token confidence set to `value`."""
    return [token.model_copy(update={"confidence": value}) for token in items]


def word(items: list[Token], text: str) -> Token:
    """Returns the first token whose text is `text`."""
    return next(token for token in items if token.text.strip().lower() == text)


def test_the_name_matches_at_the_confidence_floor(gate):
    assert gate.match(confidence(tokens("Jarvis?", 100.0), 0.5)) is not None


def test_a_token_below_the_confidence_floor_has_no_match(gate):
    assert gate.match(confidence(tokens("Jarvis?", 100.0), 0.49)) is None


def test_a_misheard_name_is_corrected_and_matches(gate):
    hit = gate.match(tokens("Jervis,", 100.0))
    assert hit is not None
    assert hit.token == "Jervis,"


def test_a_learned_alias_matches(gate, lexicon, config):
    terms, aliases = LexiconSeed(config.lexicon.seed).load()
    jarvis = next(term for term in terms if term.term == "Jarvis")
    lexicon.load(terms, [*aliases, alias("Boss", jarvis.term_id, "active")])
    assert gate.match(tokens("Boss!", 100.0)) is not None


def test_an_ordinary_phrase_has_no_name(gate):
    assert gate.match(tokens("what time is it", 100.0)) is None


def test_the_observed_ordinary_phrases_have_no_name(gate):
    assert gate.match(tokens("the jar is empty", 100.0)) is None
    assert gate.match(tokens("jar is full", 100.0)) is None


def test_a_colliding_surname_has_no_name(gate):
    assert gate.match(tokens("Jarvik,", 100.0)) is None


def test_a_false_name_inside_a_longer_word_has_no_match(gate):
    assert gate.match(tokens("Jarvison,", 100.0)) is None
    assert gate.match(tokens("Jarvislike,", 100.0)) is None


def test_the_name_split_over_two_words_matches(gate):
    hit = gate.match(tokens("Jar vis,", 100.0))
    assert hit is not None
    assert hit.token == "Jar vis,"


@pytest.mark.parametrize(
    ("text", "judged"),
    [
        ("Jarvis, what time is it", "[NAME], what time is it"),
        ("What time is it, Jarvis?", "What time is it, [NAME]?"),
        ("Hey Max, have you seen what Jarvis is doing?",
         "Hey Max, have you seen what [NAME] is doing?"),
        ("Jervis?", "[NAME]?"),
        ("So, Jar vis, the project", "So, [NAME], the project"),
        ("Jarvis. Jarvis, stop.", "[NAME]. [NAME], stop."),
    ],
)  # fmt: skip
def test_the_judge_reads_the_words_with_the_name_replaced(gate, judge, text, judged):
    assert gate.match(tokens(text, 100.0)) is not None
    assert judge.texts == [judged]


def test_a_name_the_judge_refuses_has_no_hit(listen, lexicon):
    gate = NameGate(listen, lexicon, Judge(verdict=False))
    assert gate.match(tokens("So, Jarvis was slow again, right?", 100.0)) is None


def test_words_without_the_name_reach_no_judge(gate, judge):
    assert gate.match(tokens("what time is it, Max?", 100.0)) is None
    assert judge.texts == []


@pytest.mark.parametrize(
    ("text", "verdict", "addressed"),
    [
        ("Jarvis, stop.", True, True),
        ("by the way, Jarvis is going to look at that now", False, False),
        ("and the weather", True, False),
        ("", True, False),
    ],
)
def test_a_typed_line_addresses_the_name_by_the_judge(listen, lexicon, text, verdict, addressed):
    assert NameGate(listen, lexicon, Judge(verdict)).addresses(text) is addressed


def test_a_comma_spaced_before_the_name_joins_the_word_before_it(gate, judge):
    spans = tokens("what time is it", 100.0)
    spans += [
        Token(text=" ,", start_ts=100.0, end_ts=100.1, confidence=0.9),
        Token(text=" Jarvis", start_ts=100.2, end_ts=100.4, confidence=0.9),
        Token(text="?", start_ts=100.4, end_ts=100.5, confidence=0.9),
    ]
    assert gate.match(spans) is not None
    assert judge.texts == ["what time is it , [NAME]?"]


def test_the_name_mid_sentence_starts_at_the_sentence(gate, listen):
    spans = tokens("so I asked, Jarvis, about it", 100.0)
    hit = gate.match(spans)
    assert hit is not None
    assert hit.token == "Jarvis,"
    assert hit.sentence_start_ts == pytest.approx(word(spans, "so").start_ts)
    assert hit.keep_start_ts == pytest.approx(
        hit.sentence_start_ts - listen.wake_preroll_ms / 1000.0
    )


def test_a_sentence_mark_stops_the_trim(gate):
    spans = tokens("I saw it. Then, Jarvis, spoke", 100.0)
    hit = gate.match(spans)
    assert hit is not None
    assert hit.sentence_start_ts == pytest.approx(word(spans, "then").start_ts)


def test_a_silence_gap_stops_the_trim(gate):
    spans = tokens("I saw it then, Jarvis, spoke", 100.0)
    jarvis = word(spans, "jarvis")
    shifted = [
        token.model_copy(update={"start_ts": token.start_ts + 0.5, "end_ts": token.end_ts + 0.5})
        if token.start_ts >= jarvis.start_ts - 0.01
        else token
        for token in spans
    ]
    hit = gate.match(shifted)
    assert hit is not None
    assert hit.sentence_start_ts == pytest.approx(jarvis.start_ts + 0.5)


def test_a_name_ending_the_partial_waits_for_the_next_word(gate, judge):
    full = tokens("Jarvis, what is the time", 100.0)
    assert gate.match_new(full[:1]) is None
    assert judge.texts == []
    hit = gate.match_new(full[:2])
    assert hit is not None
    assert hit.token == "Jarvis,"


def test_a_refused_name_is_judged_once_as_words_follow(listen, lexicon):
    judge = Judge(verdict=False)
    gate = NameGate(listen, lexicon, judge)
    spoken = tokens("I told Jarvis about it", 100.0)
    hits = [gate.match_new(spoken[:end]) for end in range(1, len(spoken) + 1)]
    assert hits == [None] * len(spoken)
    assert judge.texts == ["I told [NAME] about"]
