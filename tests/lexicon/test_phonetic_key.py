from jarvis.lexicon.phonetic_key import PhoneticKey


def test_spelling_joins_letters_without_accents_or_case():
    assert PhoneticKey.spelling("Gil Boa,") == "gilboa"
    assert PhoneticKey.spelling("Mukérji") == "mukerji"
    assert PhoneticKey.spelling("case-based") == "casebased"
    assert PhoneticKey.spelling("?") == ""


def test_windows_join_every_run_of_up_to_size_words():
    assert PhoneticKey.windows("Good night, Jarvis.", 2) == {
        "good",
        "night",
        "jarvis",
        "goodnight",
        "nightjarvis",
    }


def test_misheard_forms_share_the_sound_key_of_their_term():
    assert PhoneticKey.sound("Klibanoff") == PhoneticKey.sound("Klibinov") == "klpnf"
    assert PhoneticKey.sound("Gilboa") == PhoneticKey.sound("Jilbo") == "jlp"
    assert PhoneticKey.sound("Knightian") == PhoneticKey.sound("nation") == "ntn"


def test_sound_key_rewrites_digraphs_and_keeps_a_leading_vowel():
    assert PhoneticKey.sound("Schmeidler") == "skmtlr"
    assert PhoneticKey.sound("Ellsberg") == "alsprk"
    assert PhoneticKey.sound("Phil") == "fl"
    assert PhoneticKey.sound("Marinacci") == "mrnks"
    assert PhoneticKey.sound("Cicero") == "sr"


def test_w_and_h_stay_only_before_a_vowel_at_the_start_or_after_a_vowel():
    assert PhoneticKey.sound("Howard") == "hwrt"
    assert PhoneticKey.sound("Ahead") == "aht"
    assert PhoneticKey.sound("Bowl") == "pl"
