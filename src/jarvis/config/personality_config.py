from pydantic import BaseModel, Field


class PersonalityConfig(BaseModel):
    """The character preset: `preset` names `config/presets/<preset>.md` and its preferences."""

    preset: str = Field(default="jarvis", pattern=r"^[A-Za-z0-9_-]+$")
