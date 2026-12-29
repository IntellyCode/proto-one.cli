"""What a settings file may hold, and what Jarvis says about one it cannot run on."""

import re
from pathlib import Path

import pytest
import yaml

from jarvis.config import ConfigError, JarvisConfig
from jarvis.config.removed_keys import REMOVED
from jarvis.config.settings_model import setting_keys

ROOT = Path(__file__).parents[2]
DEFAULTS = ROOT / "config" / "jarvis.yaml"
GUIDE = ROOT / "docs" / "guide" / "settings.md"
ROW = re.compile(r"^\| `([a-z_]+(?:\.[a-z_]+)+)` \|", re.MULTILINE)


def load(tmp_path: Path, body: str) -> JarvisConfig:
    local = tmp_path / "local.yaml"
    local.write_text(body, encoding="utf-8")
    return JarvisConfig.load(DEFAULTS, local)


def refusal(tmp_path: Path, body: str) -> str:
    with pytest.raises(ConfigError) as caught:
        load(tmp_path, body)
    return str(caught.value)


def test_a_setting_reads_every_key_of_the_shipped_file():
    assert JarvisConfig.load(DEFAULTS).notices == []


def test_the_guide_lists_every_setting_once_and_no_other():
    listed = ROW.findall(GUIDE.read_text(encoding="utf-8"))
    assert sorted(listed) == sorted(setting_keys(JarvisConfig))


def test_the_shipped_relative_paths_resolve_against_the_project_folder():
    config = JarvisConfig.load(DEFAULTS)
    assert config.paths.data_dir == ROOT / "data"
    assert config.tts.voices_dir == ROOT / "config" / "voices"
    assert config.lexicon.seed == ROOT / "config" / "lexicon.yaml"
    assert config.sessions.registry_dir == Path.home() / ".claude" / "sessions"


@pytest.mark.parametrize("section", sorted(JarvisConfig.model_fields))
def test_every_section_refuses_a_key_it_does_not_hold(tmp_path: Path, section: str):
    message = refusal(tmp_path, f"{section}:\n  bogus_key: 1\n")
    assert f"unknown setting {section}.bogus_key" in message


@pytest.mark.parametrize(
    ("body", "line"),
    [
        (
            "listen:\n  idle_sec: 600\n",
            "unknown setting listen.idle_sec; did you mean listen.idle_s? "
            "Correct or delete the line.",
        ),
        (
            "tts:\n  idle_s: 600\n",
            "unknown setting tts.idle_s; did you mean listen.idle_s? Correct or delete the line.",
        ),
        (
            "listne:\n  idle_s: 600\n",
            "unknown setting listne; did you mean listen? Correct or delete the line.",
        ),
        (
            "zebra: 1\n",
            "unknown setting zebra; docs/guide/settings.md lists them. Correct or delete the line.",
        ),
    ],
)
def test_an_unknown_key_is_named_with_its_file_and_the_nearest_key(
    tmp_path: Path, body: str, line: str
):
    assert refusal(tmp_path, body) == f"{tmp_path / 'local.yaml'}: {line}"


def test_each_fault_gets_its_own_line(tmp_path: Path):
    body = "listen:\n  idle_s: soon\nclaude:\n  roles:\n    responder: gpt-4\nui:\n  colour: 1\n"
    lines = refusal(tmp_path, body).splitlines()
    assert len(lines) == 3
    assert all(line.startswith(f"{tmp_path / 'local.yaml'}: ") for line in lines)
    assert "listen.idle_s: " in lines[1] or "listen.idle_s: " in lines[0]


def test_a_broken_file_is_named_with_its_line(tmp_path: Path):
    message = refusal(tmp_path, "listen:\n  idle_s: [1\n")
    assert message.startswith(f"{tmp_path / 'local.yaml'} line 3: invalid YAML")


@pytest.mark.parametrize("key", sorted(REMOVED))
def test_a_removed_key_is_ignored_and_named_once(tmp_path: Path, key: str):
    *sections, leaf = key.split(".")
    body: dict = {leaf: 1}
    for section in reversed(sections):
        body = {section: body}
    config = load(tmp_path, yaml.safe_dump(body))
    assert config.notices == [
        f"{tmp_path / 'local.yaml'}: {key} is ignored: {REMOVED[key]}. Delete the line."
    ]
    assert config.model_dump() == JarvisConfig.load(DEFAULTS).model_dump()


def test_a_removed_key_beside_an_unknown_one_still_stops_the_start(tmp_path: Path):
    message = refusal(tmp_path, "turns:\n  tick_ms: 50\n  tick: 50\n")
    assert "unknown setting turns.tick" in message and "tick_ms" not in message


def test_no_removed_key_is_still_a_setting():
    assert not set(REMOVED) & set(setting_keys(JarvisConfig))


def test_a_file_that_sets_the_keys_of_daily_use_loads(tmp_path: Path):
    (tmp_path / "plugin" / "skills").mkdir(parents=True)
    switches = "".join(
        f"  {name}: true\n"
        for name in JarvisConfig.model_fields["automation"].annotation.model_fields
    )
    body = f"""
claude:
  permissions: auto
paths:
  wiki_dir: {tmp_path}
tts:
  engine: qwen
automation:
{switches}
skills:
  owner_plugin_dir: {tmp_path / "plugin"}
listen:
  idle_s: 900
  wake_sound: {tmp_path / "on.aiff"}
  wake_sound_gain_db: -3
  transcription_sound: false
sessions:
  enabled: false
audio:
  echo_dump: true
  utterance_dump: true
responder:
ui:
  global_keys:
    transcribe: ctrl+cmd+z
logging:
  debug: true
reflex:
  enabled: true
"""
    config = load(tmp_path, body)
    assert config.notices == []
    assert config.ui.global_keys["transcribe"] == "ctrl+cmd+z" and config.reflex.enabled


def test_an_old_file_with_the_owners_name_starts_and_says_so(tmp_path: Path):
    config = load(tmp_path, "owner:\n  name: Alex Moreau\n")
    [notice] = config.notices
    assert "owner is ignored" in notice and "Delete the line" in notice
