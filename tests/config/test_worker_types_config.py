import pytest
from pydantic import ValidationError

from jarvis.config.worker_types_config import WorkerTypesConfig
from tests.config.test_jarvis_config import EXPECTED


def test_the_shipped_block_loads():
    config = WorkerTypesConfig.model_validate(EXPECTED["worker_types"])
    assert (config.window_days, config.max_tasks, config.min_tasks) == (30, 60, 3)
    assert (config.min_days, config.max_new, config.max_revisions) == (2, 2, 5)
    assert (config.max_escalations, config.max_skill_chars, config.menu_max) == (2, 6000, 50)
    assert config.budget_usd == 3.50


def test_a_negative_escalation_count_is_refused():
    with pytest.raises(ValidationError):
        WorkerTypesConfig.model_validate({**EXPECTED["worker_types"], "max_escalations": -1})
