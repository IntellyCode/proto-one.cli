from jarvis.speech.clause_state import UNPLAYED, ClauseState
from jarvis.speech.utterance_cut import utterance_cut

DONE = ClauseState(1.0, True, True)
TEXTS = ["One two three four.", "Five six seven eight."]


def test_an_utterance_without_clauses_has_no_cut():
    assert utterance_cut("U-1", [], [], False) is None


def test_an_utterance_that_played_no_audio_has_no_cut():
    assert utterance_cut("U-1", TEXTS, [UNPLAYED, UNPLAYED], False) is None
    assert utterance_cut("U-1", TEXTS, [ClauseState(0.0, True, False), UNPLAYED], True) is None


def test_an_utterance_with_every_clause_finished_and_its_feed_ended_has_no_cut():
    assert utterance_cut("U-1", TEXTS, [DONE, DONE], True) is None


def test_every_clause_finished_while_the_feed_runs_cuts_at_the_last_clause_whole():
    cut = utterance_cut("U-1", TEXTS, [DONE, DONE], False)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.fraction_played == 1.0
    assert cut.unsealed is False
    assert cut.spoken_prefix == "One two three four. Five six seven eight."
    assert cut.heard_words == "Five six seven eight."


def test_a_playing_clause_contributes_its_heard_words():
    cut = utterance_cut("U-1", TEXTS, [DONE, ClauseState(0.5, True, False)], False)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.clause_text == "Five six seven eight."
    assert cut.spoken_prefix == "One two three four. Five six"
    assert cut.heard_words == "Five six"


def test_a_clause_between_two_clauses_cuts_before_the_clause_that_waits():
    cut = utterance_cut("U-1", TEXTS, [DONE, ClauseState(0.0, True, False)], True)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.fraction_played == 0.0
    assert cut.spoken_prefix == "One two three four."
    assert cut.heard_words == ""


def test_a_clause_the_player_has_not_received_is_unheard():
    cut = utterance_cut("U-1", TEXTS, [DONE, UNPLAYED], True)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.unsealed is True
    assert cut.spoken_prefix == "One two three four."


def test_an_unsealed_clause_credits_the_floor_of_its_words():
    text = "one two three four five six"
    cut = utterance_cut("U-1", [text], [ClauseState(0.95, False, False)], True)
    assert cut is not None
    assert cut.unsealed is True
    assert cut.heard_words == "one two three four five"
    assert cut.spoken_prefix == "one two three four five"


def test_clauses_after_the_cut_clause_are_unheard():
    texts = ["One.", "Two three.", "Four."]
    states = [DONE, ClauseState(0.5, True, False), ClauseState(0.0, True, False)]
    cut = utterance_cut("U-1", texts, states, True)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.spoken_prefix == "One. Two"
