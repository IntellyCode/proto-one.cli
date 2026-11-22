from jarvis.config.skills_config import SkillsConfig
from tests.config.test_jarvis_config import EXPECTED


def test_the_shipped_block_loads():
    config = SkillsConfig.model_validate(EXPECTED["skills"])
    assert config.menu_max == 50
    assert config.owner_plugin_dir is None
