from pathlib import Path

from loguru import logger

from jarvis.skills.lenient_front_matter import lenient_front_matter
from jarvis.skills.skill import Skill


class SkillSource:
    """A folder of skills, one subfolder per skill, each holding a `SKILL.md`.

    `writable` is True for the learned source, whose skills carry `learned`, and False for the
    owner's. A source only reads.
    """

    def __init__(self, root: Path, writable: bool):
        self.root = root
        self.writable = writable

    def all(self) -> list[Skill]:
        """Returns every skill in the folder, sorted by name.

        A subfolder counts when its name starts with a letter or a digit and it holds a
        `SKILL.md` whose front matter reads and carries a `description`. A skill file that fails
        either check is logged and left out. A missing folder reads as empty;
        an unreadable one reads as empty with a warning.
        """
        try:
            folders = sorted(self.root.iterdir())
        except FileNotFoundError:
            return []
        except OSError as error:
            logger.warning("Skills folder {} is unreadable: {!r}", self.root, error)
            return []
        skills = []
        for folder in folders:
            file = folder / "SKILL.md"
            if not folder.is_dir() or not folder.name[:1].isalnum() or not file.is_file():
                continue
            try:
                front, body = lenient_front_matter(file.read_text())
                description = " ".join(str(front["description"]).split())
            except (OSError, ValueError, KeyError) as error:
                logger.warning("Skill {} is left out: {!r}", folder.name, error)
                continue
            skills.append(
                Skill(
                    name=folder.name,
                    description=description,
                    text=body.strip(),
                    folder=folder,
                    learned=self.writable,
                )
            )
        return skills
