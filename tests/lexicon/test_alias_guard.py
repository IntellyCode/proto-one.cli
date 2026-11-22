import pytest

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.ordinary_words import OrdinaryWords
from tests.lexicon.samples import term

JARVIS = term("Jarvis")
KNIGHTIAN = term("Knightian")
MUKERJI = term("Mukerji")


@pytest.fixture
def guard(lexicon_config: LexiconConfig, ordinary: OrdinaryWords) -> AliasGuard:
    guard = AliasGuard(lexicon_config, ordinary, "Jarvis")
    guard.load([JARVIS, KNIGHTIAN, MUKERJI, term("Mukherjee", "known"), term("Gilbo", "retired")])
    return guard


def test_passes_a_misheard_name(guard: AliasGuard):
    assert guard.refuses("Jervis", JARVIS, set()) is None
    assert guard.refuses("nation uncertainty", term("Knightian uncertainty"), set()) is None


def test_refuses_a_single_ordinary_word(guard: AliasGuard):
    assert guard.refuses("nation", KNIGHTIAN, set()) == "an ordinary word"
    assert guard.refuses("Nation", KNIGHTIAN, set()) == "an ordinary word"


def test_refuses_a_span_under_three_letters(guard: AliasGuard):
    assert guard.refuses("Jv", JARVIS, set()) == "shorter than 3 letters"


def test_refuses_a_span_far_from_its_term(guard: AliasGuard):
    reason = guard.refuses("Zorbleck", JARVIS, set())
    assert reason is not None and reason.endswith("from Jarvis")


def test_refuses_a_span_equal_to_another_term(guard: AliasGuard):
    assert guard.refuses("Mukherjee", MUKERJI, set()) == "another term"
    assert guard.refuses("Gilbo", term("Gilboa"), set()) is None


def test_refuses_a_span_the_owner_typed(guard: AliasGuard):
    assert guard.refuses("Mukerjee", MUKERJI, {"mukerjee"}) == "typed by the owner"
    knightian = term("Knightian uncertainty")
    assert guard.refuses("night uncertainty", knightian, {"night", "uncertainty"}) is None
    assert guard.refuses("night uncertainty", knightian, {"nightuncertainty"}) is not None


def test_passes_an_ordinary_word_only_inside_a_phrase(guard: AliasGuard):
    knightian = term("Knightian uncertainty")
    assert guard.refuses("night", KNIGHTIAN, set()) == "an ordinary word"
    assert guard.refuses("night uncertainty", knightian, set()) is None
    assert guard.refuses("night in uncertainty", knightian, set()) is None


def test_the_assistants_own_name_takes_the_wider_distance_and_typed_spans(guard: AliasGuard):
    assert guard.refuses("Zorpit", JARVIS, {"zorpit"}) is None
    reason = guard.refuses("Zorpit", MUKERJI, set())
    assert reason is not None and reason.endswith("from Mukerji")
    assert guard.refuses("Zorbek", JARVIS, set()) is not None


def test_the_name_takes_the_wider_distance_for_a_single_word_only(guard: AliasGuard):
    assert guard.refuses("Darmi", JARVIS, set()) is None
    for span in ("are we", "a virus", "the service", "our base"):
        reason = guard.refuses(span, JARVIS, set())
        assert reason is not None and reason.endswith("from Jarvis")
