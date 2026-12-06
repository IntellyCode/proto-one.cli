from jarvis.speech.clause_state import UNPLAYED, ClauseState
from jarvis.speech.utterance_cut import utterance_cut as cut_of

DONE = ClauseState(1.0, True, True)
TEXTS = ["One two three four.", "Five six seven eight."]
POCKET = 15.5
GROUP = "One two three. Four five six. Seven eight nine. Ten eleven twelve."


def utterance_cut(utterance_id, texts, states, fed, chars_per_s, speech_ids=None):
    """Returns `cut_of` with every clause outside a speak call unless `speech_ids` names them."""
    return cut_of(utterance_id, texts, states, fed, chars_per_s, speech_ids or [None] * len(texts))


def test_an_utterance_without_clauses_has_no_cut():
    assert utterance_cut("U-1", [], [], False, POCKET) is None


def test_an_utterance_that_played_no_audio_has_no_cut():
    assert utterance_cut("U-1", TEXTS, [UNPLAYED, UNPLAYED], False, POCKET) is None
    states = [ClauseState(0.0, True, False), UNPLAYED]
    assert utterance_cut("U-1", TEXTS, states, True, POCKET) is None


def test_an_utterance_with_every_clause_finished_and_its_feed_ended_has_no_cut():
    assert utterance_cut("U-1", TEXTS, [DONE, DONE], True, POCKET) is None


def test_every_clause_finished_while_the_feed_runs_cuts_at_the_last_clause_whole():
    cut = utterance_cut("U-1", TEXTS, [DONE, DONE], False, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.fraction_played == 1.0
    assert cut.unsealed is False
    assert cut.spoken_prefix == "One two three four. Five six seven eight."


def test_a_playing_sealed_clause_contributes_its_heard_words():
    cut = utterance_cut("U-1", TEXTS, [DONE, ClauseState(0.5, True, False)], False, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.clause_text == "Five six seven eight."
    assert cut.spoken_prefix == "One two three four. Five six"


def test_a_clause_between_two_clauses_cuts_before_the_clause_that_waits():
    cut = utterance_cut("U-1", TEXTS, [DONE, ClauseState(0.0, True, False)], True, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.fraction_played == 0.0
    assert cut.spoken_prefix == "One two three four."


def test_a_clause_the_player_has_not_received_is_unheard():
    cut = utterance_cut("U-1", TEXTS, [DONE, UNPLAYED], True, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.unsealed is True
    assert cut.spoken_prefix == "One two three four."


def test_an_unsealed_clause_credits_the_words_that_end_within_its_played_seconds():
    text = "one two three four five six"
    cut = utterance_cut("U-1", [text], [ClauseState(0.95, False, False, 1.0)], True, POCKET)
    assert cut is not None
    assert cut.unsealed is True
    assert cut.spoken_prefix == "one two three"


def test_a_cut_two_seconds_into_an_unsealed_group_credits_the_words_it_reaches_at_pocket_rate():
    state = ClauseState(0.3, False, False, 2.0)
    cut = utterance_cut("U-1", [GROUP], [state], True, POCKET)
    assert cut is not None
    assert cut.unsealed is True
    assert cut.spoken_prefix == "One two three. Four five six."
    assert len(cut.spoken_prefix) <= 2.0 * POCKET


def test_a_sealed_group_credits_its_fraction_of_the_words():
    cut = utterance_cut("U-1", [GROUP], [ClauseState(0.5, True, False, 2.0)], True, POCKET)
    assert cut is not None
    assert cut.spoken_prefix == "One two three. Four five six."


def test_clauses_after_the_cut_clause_are_unheard():
    texts = ["One.", "Two three.", "Four."]
    states = [DONE, ClauseState(0.5, True, False), ClauseState(0.0, True, False)]
    cut = utterance_cut("U-1", texts, states, True, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.spoken_prefix == "One. Two"


def test_a_cut_during_a_paragraph_silence_credits_none_of_the_next_group():
    texts = ["One two.", "Three four five.", "Six seven."]
    states = [DONE, ClauseState(0.0, True, False, 0.0), UNPLAYED]
    cut = utterance_cut("U-1", texts, states, True, POCKET)
    assert cut is not None
    assert cut.clause_index == 1
    assert cut.spoken_prefix == "One two."


def test_a_cut_names_the_speech_id_of_its_clause_and_the_played_words_of_that_id_alone():
    texts = ["One two.", "Three four five.", "Six seven eight nine."]
    states = [DONE, DONE, ClauseState(0.5, True, False)]
    cut = utterance_cut("U-1", texts, states, True, POCKET, ["S1", "S2", "S2"])
    assert cut is not None
    assert cut.speech_id == "S2"
    assert cut.speech_prefix == "Three four five. Six seven"
    assert cut.spoken_prefix == "One two. Three four five. Six seven"


def test_a_cut_in_a_clause_without_a_speech_id_has_no_speech_prefix():
    cut = utterance_cut("U-1", TEXTS, [DONE, ClauseState(0.5, True, False)], False, POCKET)
    assert cut is not None
    assert (cut.speech_id, cut.speech_prefix) == (None, "")


def test_a_stop_between_two_calls_names_the_finished_lines_as_played():
    cut = utterance_cut(
        "U-1", TEXTS, [DONE, DONE], False, POCKET, ["S1", "S2"]
    )
    assert cut is not None
    assert (cut.speech_id, cut.speech_prefix) == (None, "")
    assert cut.played_ids == ["S1", "S2"]


def test_a_paragraph_break_ending_a_clause_stays_in_the_spoken_prefix():
    texts = ["One two.\n\n", "Three four.\n\n", "Five six seven eight."]
    cut = utterance_cut("U-1", texts, [DONE, DONE, ClauseState(0.5, True, False)], False, POCKET)
    assert cut is not None
    assert cut.clause_text == "Five six seven eight."
    assert cut.spoken_prefix == "One two.\n\nThree four.\n\nFive six"
    cut = utterance_cut("U-1", texts, [DONE, DONE, UNPLAYED], True, POCKET)
    assert cut is not None
    assert cut.spoken_prefix == "One two.\n\nThree four."
