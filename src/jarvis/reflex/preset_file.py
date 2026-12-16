from pydantic import BaseModel

from jarvis.reflex.fallbacks import Fallbacks
from jarvis.reflex.head_class import HeadClass


class PresetFile(BaseModel):
    """The reflex file of a preset: the fallback phrases and the classes."""

    fallbacks: Fallbacks
    classes: dict[str, HeadClass]
