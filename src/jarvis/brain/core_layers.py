from jarvis.personality import Personality
from jarvis.personality.standing_sections import StandingSections
from jarvis.skills.skills import Skills


class CoreLayers:
    """The layers every session prompt shares: the enclave, the standing sections and skills.

    `enclave` is the whole character essay; `standing` is the defaults section and the memory
    section of `StandingSections`; `skills` names the owner's skills.
    """

    def __init__(self, personality: Personality, standing: StandingSections, skills: Skills):
        self._personality = personality
        self._standing = standing
        self._skills = skills

    def enclave(self) -> str:
        """Returns the whole character essay."""
        return self._personality.core.text()

    def standing(self) -> str | None:
        """Returns the defaults section and the memory section, None while both are empty."""
        return self._standing.text()

    def skills(self) -> str | None:
        """Returns the owner's skills listing, None while no skill exists."""
        return self._skills.listing()
