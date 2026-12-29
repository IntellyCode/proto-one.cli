import pytest

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from tests.lexicon.samples import CONTROLS, CORRECTED, TERMS, final


@pytest.fixture
def matcher(lexicon_config: LexiconConfig, ordinary: OrdinaryWords) -> LexiconMatcher:
    matcher = LexiconMatcher(lexicon_config, ordinary)
    matcher.load(TERMS, [], [], [])
    return matcher


@pytest.mark.parametrize(("heard", "meant"), CORRECTED)
def test_corrects_recorded_greedy_mishearings(matcher: LexiconMatcher, heard: str, meant: str):
    corrected = matcher.correct(final(heard))
    assert corrected.text == meant
    assert corrected.raw_text == heard
    assert all(correction.method == "fuzzy" for correction in corrected.corrections)


def test_leaves_control_sentences_unchanged(matcher: LexiconMatcher):
    for heard in CONTROLS:
        assert matcher.correct(final(heard)) == final(heard), heard


def test_correction_names_the_raw_span_and_its_times(matcher: LexiconMatcher):
    heard = final("Jarvis, what do Klibinov, Merinaxi and Mukerji say?")
    [first, second] = matcher.correct(heard).corrections
    assert (first.raw_span, first.term, first.method) == ("Klibinov", "Klibanoff", "fuzzy")
    assert (first.start_ts, first.end_ts) == (13.0, 13.5)
    assert first.cost == pytest.approx(0.183, abs=0.001)
    assert second.raw_span == "Merinaxi"


@pytest.mark.parametrize(("heard", "meant"), CORRECTED)
def test_correction_offsets_span_the_term_in_the_corrected_text(
    matcher: LexiconMatcher, heard: str, meant: str
):
    text, corrections = matcher.correct_words(final(heard).words)
    assert text == meant
    assert corrections
    assert all(text[c.start : c.end] == c.term for c in corrections)


def test_fillers_and_their_timestamps_stay_untouched(matcher: LexiconMatcher):
    heard = final("Jarvis, um, what did Jilbo write about uh case based decisions?")
    corrected = matcher.correct(heard)
    assert corrected.text == "Jarvis, um, what did Gilboa write about uh case based decisions?"
    assert corrected.words == heard.words
    assert corrected.tokens == heard.tokens


def test_a_known_term_protects_its_spelling(lexicon_config: LexiconConfig, ordinary: OrdinaryWords):
    matcher = LexiconMatcher(lexicon_config, ordinary)
    heard = final("Read me the one by Mukherjee.")
    matcher.load(["Mukerji"], [], [], [])
    assert matcher.correct(heard).text == "Read me the one by Mukerji."
    matcher.load(["Mukerji"], ["Mukherjee"], [], [])
    assert matcher.correct(heard) == heard


def test_an_active_alias_maps_at_cost_zero(matcher: LexiconMatcher):
    matcher.load(["Jarvis"], [], [("Jarba", "Jarvis")], [])
    [correction] = matcher.correct(final("Hello Jarba.")).corrections
    assert (correction.method, correction.cost) == ("alias", 0.0)


def test_a_multi_word_alias_matches_only_the_whole_phrase(matcher: LexiconMatcher):
    matcher.load(
        ["Knightian uncertainty"], [], [("nation uncertainty", "Knightian uncertainty")], []
    )
    corrected = matcher.correct(final("Risk or nation uncertainty?"))
    assert corrected.text == "Risk or Knightian uncertainty?"
    assert matcher.correct(final("The nation voted.")) == final("The nation voted.")


def test_a_blocked_alias_protects_its_span(matcher: LexiconMatcher):
    heard = final("as Jervis, so my personal assistant")
    matcher.load(["Jarvis"], [], [], ["Jervis"])
    assert matcher.correct(heard) == heard


def test_an_alias_of_an_absent_term_takes_no_part(matcher: LexiconMatcher):
    heard = final("What did Bilboa write?")
    matcher.load(["Gilboa"], [], [("Bilboa", "Gilbo")], [])
    assert matcher.correct(heard) == heard


def test_windows_stay_inside_one_clause(matcher: LexiconMatcher):
    matcher.load(["Alex Moreau"], [], [("Denny Xenius", "Alex Moreau")], [])
    assert matcher.correct(final("This is Denny Xenius.")).text == "This is Alex Moreau."
    assert matcher.correct(final("Denny, Xenius.")) == final("Denny, Xenius.")


def test_mentions_lists_terms_spelled_exactly(matcher: LexiconMatcher):
    matcher.load(["Gilboa"], ["Mukherjee"], [], [])
    mentioned = matcher.mentions("Gilboa, Mukherjee and Ellsberg on Gil Boa.")
    assert mentioned == ["Gilboa", "Mukherjee"]
