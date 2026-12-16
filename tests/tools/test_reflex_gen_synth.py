from tools.reflex.common import CLASSES, DEFINITIONS
from tools.reflex.gen_synth import merge
from tools.reflex.gen_synth_lib import PERSONAS, prompt


def test_every_class_has_a_definition_line():
    lines = DEFINITIONS.splitlines()
    for cls in CLASSES:
        assert any(line.startswith(cls + ":") for line in lines), cls


def test_prompt_names_the_class_its_meaning_and_the_length_mix():
    text = prompt("casual", "reminder", 10, ["email and calendar"])
    assert f"Persona: {PERSONAS['casual']}." in text
    assert "Class: reminder" in text
    assert "Meaning: reminder: asks to be reminded" in text
    assert "Length mix over the 10: about 6 of 1 to 6 words and 4 of 7 to 30 words." in text


def test_merge_keeps_each_text_once_letter_case_aside_in_order():
    results = [
        [dict(text="Ok.", label="go_ahead")],
        [dict(text="ok.", label="go_ahead"), dict(text="Yes.", label="go_ahead")],
    ]
    assert [row["text"] for row in merge(results)] == ["Ok.", "Yes."]
