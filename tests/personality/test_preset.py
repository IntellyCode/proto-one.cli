from pathlib import Path

from jarvis.personality.preset import Preset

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
