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


@pytest.fixture
def gate(listen: ListenConfig, lexicon: LexiconMatcher) -> NameGate:
    return NameGate(listen, lexicon)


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
    "text",
    [
        "Jarvis, what time is it",
        "What time is it, Jarvis.",
        "What time is it, Jarvis?",
        "So, Jarvis, what time is it",
        "I saw it. Jarvis, hello",
        "Jarvis?",
        "I asked. Jarvis? Please",
        "Hey Jarvis, you there?",
    ],
)
def test_the_name_spoken_to_jarvis_wakes(gate, text):
    assert gate.match(tokens(text, 100.0)) is not None


@pytest.mark.parametrize(
    "text",
    [
        "Jarvis",
        "Jarvis what time is it",
        "I told Max about Jarvis",
        "I told Max, Jarvis is great",
        "Is that Jarvis?",
        "Jarvis is great, Max",
        "Look alive Jarvis",
        "Hey Jarvis what time is it",
        "Hello Jarvis",
    ],
)
def test_the_name_mentioned_stays_asleep(gate, text):
    assert gate.match(tokens(text, 100.0)) is None


@pytest.mark.parametrize(
    ("text", "wakes"),
    [
        ("Jarvis, stop.", True),
        ("Okay, Jarvis, look at this", True),
        ("Thanks, Jarvis.", True),
        ("So, Jarvis?", True),
        ("Jarvis.", True),
        ("by the way, Jarvis is going to look at that now", False),
        ("I told Jarvis.", False),
        ("you know how cool Jarvis is", False),
    ],
)
def test_the_name_wakes_with_a_comma_after_it_or_a_sentence_mark_after_a_break(
    gate, text, wakes
):
    assert (gate.match(tokens(text, 100.0)) is not None) is wakes


@pytest.mark.parametrize(
    ("text", "addressed"),
    [
        ("Jarvis, stop.", True),
        ("Jarvis.", True),
        ("Jarvis, actually make it Tuesday", True),
        ("by the way, Jarvis is going to look at that now", False),
        ("you know how cool Jarvis is", False),
        ("and the weather", False),
        ("", False),
    ],
)
def test_a_typed_line_addresses_the_name_by_the_wake_rule(gate, text, addressed):
    assert gate.addresses(text) is addressed


def test_a_comma_spaced_before_the_name_wakes(gate):
    spans = tokens("what time is it", 100.0)
    spans += [
        Token(text=" ,", start_ts=100.0, end_ts=100.1, confidence=0.9),
        Token(text=" Jarvis", start_ts=100.2, end_ts=100.4, confidence=0.9),
        Token(text="?", start_ts=100.4, end_ts=100.5, confidence=0.9),
    ]
    assert gate.match(spans) is not None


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


def test_a_comma_in_the_next_partial_still_wakes(gate):
    full = tokens("Jarvis, what is the time", 100.0)
    assert gate.match_new(full[:1]) is None
    hit = gate.match_new(full[:2])
    assert hit is not None
    assert hit.token == "Jarvis,"


def test_a_name_mid_sentence_stays_asleep_as_words_follow(gate):
    spoken = tokens("I told Jarvis about it", 100.0)
    hits = [gate.match_new(spoken[:end]) for end in range(1, len(spoken) + 1)]
    assert hits == [None] * len(spoken)


def test_strict_wake_needs_a_comma_after_the_name(listen, lexicon):
    general = NameGate(listen, lexicon)
    strict = NameGate(listen.model_copy(update={"wake": "strict"}), lexicon)
    comma = tokens("Jarvis, open mail", 100.0)
    sentence = tokens("Open mail. Jarvis.", 100.0)
    assert general.match(comma) is not None
    assert strict.match(comma) is not None
    assert general.match(sentence) is not None
    assert strict.match(sentence) is None
    assert general.addresses("Open mail. Jarvis.")
    assert not strict.addresses("Open mail. Jarvis.")


def test_the_address_classifier_judges_in_place_of_the_comma(listen, lexicon):
    heard: list[str] = []

    def addressing(text: str) -> bool:
        heard.append(text)
        return "time" in text

    gate = NameGate(listen, lexicon, addressing)

    assert gate.match(tokens("Jarvis what time is it?", 100.0)) is not None
    assert gate.match(tokens("Honestly, Jarvis, the project is slow.", 100.0)) is None
    assert heard == ["[NAME] what time is it?", "Honestly, [NAME], the project is slow."]
