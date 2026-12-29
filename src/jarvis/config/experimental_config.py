from pydantic import BaseModel

from jarvis.config.interpretation_config import InterpretationConfig


class ExperimentalConfig(BaseModel):
    """The features under trial, one section each."""

    interpretation: InterpretationConfig
