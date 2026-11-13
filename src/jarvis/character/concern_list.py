import re

from jarvis.memory.personality_store import PersonalityStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.core_character import CoreCharacter

COMMITMENT = re.compile(r"^\d+\.\s+", re.MULTILINE)


class ConcernList:
    """The concerns every appraisal is judged against, generated from `core.md` and the traits.

    `K-commit-<n>` is the n-th Commitment of `core.md`; `K-understand` is understanding what Jarvis
    reads and the world it describes; each active `interest` trait adds `K-interest-<trait_id>`;
    `K-owner` is the relationship with the owner; `K-craft` is Jarvis's own work.
    """

    def __init__(
        self, core: CoreCharacter, personality: PersonalityStore, owner: OwnerName
    ) -> None:
        self._core = core
        self._personality = personality
        self._owner = owner

    async def concerns(self) -> dict[str, str]:
        """Returns the concern texts by id, in list order."""
        commitments = [
            " ".join(chunk.split())
            for chunk in COMMITMENT.split(self._core.section("Commitments"))
            if chunk.strip()
        ]
        concerns = {f"K-commit-{n}": text for n, text in enumerate(commitments, 1)}
        concerns["K-understand"] = "Understanding what I read and the world it describes."
        for trait in await self._personality.traits(["active"]):
            if trait.family == "interest":
                concerns[f"K-interest-{trait.trait_id}"] = trait.text
        owner = self._owner.label
        concerns["K-owner"] = (
            f"My relationship with {owner}: being useful to {owner} and enjoying our "
            "conversations."
        )
        concerns["K-craft"] = "Doing my own work well: answers, citations and timing."
        return concerns

    async def render(self) -> str:
        """Returns one line per concern, `<id>: <text>`."""
        return "\n".join(f"{key}: {text}" for key, text in (await self.concerns()).items())
