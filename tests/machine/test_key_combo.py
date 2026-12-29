import pytest

from jarvis.machine.macos.key_combo import KeyCombo


def test_a_combination_parses_to_carbon_flags_and_a_key_code():
    assert KeyCombo.parse("ctrl+cmd+m") == KeyCombo(modifiers=0x1000 | 0x100, code=46)
    assert KeyCombo.parse("option+cmd+grave") == KeyCombo(modifiers=0x800 | 0x100, code=50)


def test_an_unknown_name_raises():
    with pytest.raises(ValueError):
        KeyCombo.parse("hyper+m")
