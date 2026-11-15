from jarvis.lexicon.phonetic_key import PhoneticKey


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
