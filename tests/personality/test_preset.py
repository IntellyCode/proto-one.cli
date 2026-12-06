from pathlib import Path

from jarvis.personality.preset import Preset, default_preferences_path, preset_path, reflex_path

JARVIS = Path(__file__).parents[2] / "config" / "presets" / "jarvis.md"


def test_the_jarvis_preset_carries_its_aliases_and_essay():
    preset = Preset(JARVIS)
    assert preset.aliases == ["Jervis", "Narvis", "Garvis", "Darvis", "Charvis"]
    assert preset.essay.startswith("I am {name}. I work beside {owner} on his Mac")
    assert preset.essay.endswith("stays where it is.\n")
    assert "#" not in preset.essay


def test_the_essay_is_the_body_below_the_title(tmp_path):
    path = tmp_path / "mine.md"
    path.write_text("---\naliases: [Ava]\n---\n# Mine\n\nI am {name}.\n\nI listen.\n")
    preset = Preset(path)
    assert (preset.aliases, preset.essay) == (["Ava"], "I am {name}.\n\nI listen.\n")


def test_the_paths_of_a_preset_sit_side_by_side(tmp_path):
    assert preset_path(tmp_path, "ada") == tmp_path / "presets" / "ada.md"
    assert default_preferences_path(tmp_path, "ada") == tmp_path / "presets" / "ada.preferences.md"


def test_the_reflex_phrases_sit_beside_the_preset(tmp_path):
    assert reflex_path(tmp_path, "ada") == tmp_path / "presets" / "ada.reflex.yaml"
