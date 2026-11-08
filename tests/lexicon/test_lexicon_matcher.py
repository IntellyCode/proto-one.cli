import random
import statistics
import time

import pytest

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.config.words_config import WordsConfig
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from tests.lexicon.samples import CONTROLS, CORRECTED, TERMS, alias, final, term


@pytest.fixture
def matcher(
    lexicon_config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig
) -> LexiconMatcher:
    matcher = LexiconMatcher(lexicon_config, ordinary, words)
    matcher.load([term(text) for text in TERMS], [])
    return matcher


@pytest.mark.parametrize(("heard", "meant"), CORRECTED)
def test_corrects_recorded_greedy_mishearings(matcher: LexiconMatcher, heard: str, meant: str):
    corrected = matcher.correct(final(heard))
    assert corrected.text == meant
    assert corrected.raw_text == heard
    assert all(correction.method == "fuzzy" for correction in corrected.corrections)


@pytest.mark.parametrize("heard", CONTROLS)
def test_leaves_control_sentences_unchanged(matcher: LexiconMatcher, heard: str):
    assert matcher.correct(final(heard)) == final(heard)


def test_correction_names_the_raw_span_and_its_times(matcher: LexiconMatcher):
    heard = final("Jarvis, what do Klibinov, Merinaxi and Mukerji say?")
    [first, second] = matcher.correct(heard).corrections
    assert (first.raw_span, first.term, first.term_id) == ("Klibinov", "Klibanoff", "L-Klibanoff")
    assert (first.start_ts, first.end_ts) == (13.0, 13.5)
    assert first.alias_id is None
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


def test_correct_words_is_the_one_path_for_finals(matcher: LexiconMatcher):
    heard = final("Jarvis, what do Klibinov, Merinaxi and Mukerji say?")
    text, corrections = matcher.correct_words(heard.words)
    corrected = matcher.correct(heard)
    assert (corrected.text, corrected.corrections) == (text, corrections)


def test_a_shared_filler_is_excluded_from_a_correction(
    lexicon_config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig
):
    matcher = LexiconMatcher(
        lexicon_config, ordinary, words.model_copy(update={"filler": [*words.filler, "jilbo"]})
    )
    matcher.load([term("Gilboa")], [])
    heard = final("As Jilbo says.")
    assert matcher.correct(heard) == heard


def test_fillers_and_their_timestamps_stay_untouched(matcher: LexiconMatcher):
    heard = final("Jarvis, um, what did Jilbo write about uh case based decisions?")
    corrected = matcher.correct(heard)
    assert corrected.text == "Jarvis, um, what did Gilboa write about uh case based decisions?"
    assert corrected.words == heard.words
    assert corrected.tokens == heard.tokens


def test_a_known_term_protects_its_spelling(
    lexicon_config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig
):
    matcher = LexiconMatcher(lexicon_config, ordinary, words)
    heard = final("Read me the one by Mukherjee.")
    matcher.load([term("Mukerji")], [])
    assert matcher.correct(heard).text == "Read me the one by Mukerji."
    matcher.load([term("Mukerji"), term("Mukherjee", "known")], [])
    assert matcher.correct(heard) == heard


def test_an_active_alias_maps_at_cost_zero(matcher: LexiconMatcher):
    matcher.load([term("Jarvis")], [alias("Jarba", "L-Jarvis", "active")])
    [correction] = matcher.correct(final("Hello Jarba.")).corrections
    assert (correction.method, correction.alias_id, correction.cost) == ("alias", "AL-Jarba", 0.0)


def test_a_multi_word_alias_matches_only_the_whole_phrase(matcher: LexiconMatcher):
    knightian = term("Knightian uncertainty")
    matcher.load([knightian], [alias("nation uncertainty", knightian.term_id, "active")])
    corrected = matcher.correct(final("Risk or nation uncertainty?"))
    assert corrected.text == "Risk or Knightian uncertainty?"
    assert matcher.correct(final("The nation voted.")) == final("The nation voted.")


def test_a_blocked_alias_protects_its_span(matcher: LexiconMatcher):
    heard = final("as Jervis, so my personal assistant")
    matcher.load([term("Jarvis")], [alias("Jervis", "L-Jarvis", "blocked")])
    assert matcher.correct(heard) == heard


def test_candidate_and_retired_entries_take_no_part(matcher: LexiconMatcher):
    heard = final("What did Bilboa write?")
    matcher.load(
        [term("Gilboa"), term("Gilbo", "retired")],
        [alias("Bilboa", "L-Gilboa", "candidate"), alias("Bilboa", "L-Gilbo", "retired")],
    )
    assert matcher.correct(heard) == heard


def test_windows_stay_inside_one_clause(matcher: LexiconMatcher):
    matcher.load([term("Denis Zenios")], [alias("Denny Xenius", "L-Denis Zenios", "active")])
    assert matcher.correct(final("This is Denny Xenius.")).text == "This is Denis Zenios."
    assert matcher.correct(final("Denny, Xenius.")) == final("Denny, Xenius.")


def test_disabled_lexicon_returns_the_final_unchanged(
    lexicon_config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig
):
    matcher = LexiconMatcher(
        lexicon_config.model_copy(update={"enabled": False}), ordinary, words
    )
    matcher.load([term("Jarvis")], [])
    assert matcher.correct(final("Hey Javis.")) == final("Hey Javis.")
    assert matcher.correct_words(final("Hey Javis.").words) == ("Hey Javis.", [])


def test_mentions_lists_terms_spelled_exactly(matcher: LexiconMatcher):
    matcher.load([term("Gilboa"), term("Mukherjee", "known"), term("Ellsberg", "retired")], [])
    mentioned = matcher.mentions("Gilboa, Mukherjee and Ellsberg on Gil Boa.")
    assert [found.term for found in mentioned] == ["Gilboa", "Mukherjee"]


def test_median_time_on_200_active_entries_is_under_5_ms(
    lexicon_config: LexiconConfig, ordinary: OrdinaryWords, words: WordsConfig
):
    generator = random.Random(7)
    letters = "bcdfgklmnprstvz"
    vowels = "aeiou"

    def name() -> str:
        size = generator.randint(2, 4)
        return "".join(generator.choice(letters) + generator.choice(vowels) for _ in range(size))

    matcher = LexiconMatcher(lexicon_config, ordinary, words)
    matcher.load([term(name().title(), term_id=f"L-{i}") for i in range(200)], [])
    filler = "so I would like to ask about the model and what it says".split()
    transcripts = [
        final(" ".join(generator.sample(filler, 10) + [name().title(), name()])) for _ in range(50)
    ]
    times = []
    for transcript in transcripts:
        started = time.process_time()
        matcher.correct(transcript)
        times.append(time.process_time() - started)
    median_ms = statistics.median(times) * 1000
    print(f"matcher median {median_ms:.3f} ms, max {max(times) * 1000:.3f} ms")
    assert median_ms < 5.0
