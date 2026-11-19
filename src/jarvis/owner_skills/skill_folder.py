from pathlib import Path

from loguru import logger

from jarvis.owner_skills.lenient_front_matter import lenient_front_matter
from jarvis.owner_skills.owner_skill import OwnerSkill


class SkillFolder:
    """The folder of the owner's skills, one subfolder per skill, each holding a `SKILL.md`."""

    def __init__(self, root: Path):
        self.root = root

    def all(self) -> list[OwnerSkill]:
        """Returns every skill in the folder, sorted by name.

        A subfolder counts when its name starts with a letter or a digit and it holds a
        `SKILL.md` whose front matter reads and carries a `description`. A skill file that fails
        either check is logged and left out.
        """
        skills = []
        for folder in sorted(self.root.iterdir()):
            file = folder / "SKILL.md"
            if not folder.is_dir() or not folder.name[:1].isalnum() or not file.is_file():
                continue
            try:
                front, body = lenient_front_matter(file.read_text())
                description = " ".join(str(front["description"]).split())
            except (ValueError, KeyError) as error:
                logger.warning("Skill {} is left out: {!r}", folder.name, error)
                continue
            skills.append(
                OwnerSkill(
                    name=folder.name, description=description, text=body.strip(), folder=folder
                )
            )
        return skills
