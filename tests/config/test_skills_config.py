from jarvis.config.skills_config import SkillsConfig


def test_the_shipped_block_loads():
    assert SkillsConfig.model_validate({"owner_plugin_dir": None}).owner_plugin_dir is None
