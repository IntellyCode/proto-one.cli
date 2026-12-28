import pytest

from tests.rig.rig import Rig
from tests.rig.setup import scenario_config


@pytest.fixture
def rig(base_config, tmp_path, monkeypatch) -> Rig:
    return Rig(scenario_config(base_config, tmp_path), monkeypatch)
