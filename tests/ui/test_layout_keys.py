from jarvis.ui.layout_keys import KEY_M, LayoutKeys


def test_the_characters_of_the_m_key_cover_each_layout_once():
    typed = {(KEY_M, False): ["m", "ь", "μ"], (KEY_M, True): ["M", "Ь", "Μ"]}
    keys = LayoutKeys(lambda code, shift: typed[(code, shift)])
    assert keys.characters(KEY_M) == ["m", "ь", "μ", "M", "Ь", "Μ"]


def test_an_empty_translation_falls_back_to_m_and_capital_m():
    assert LayoutKeys(lambda code, shift: []).characters(KEY_M) == ["m", "M"]
