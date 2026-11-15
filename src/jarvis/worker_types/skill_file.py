from pathlib import Path

import yaml

from jarvis.worker_types.worker_type import WorkerType


def front_matter(text: str) -> tuple[dict, str]:
    """Splits `SKILL.md` text into its front matter mapping and its body.

    Raises:
        ValueError: The text opens without a `---` block, the block is unclosed, or its YAML is
            unreadable or holds something other than a mapping.
    """
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md opens without a front matter block")
    end = text.find("\n---\n", 4)
    if end == -1:
        raise ValueError("the front matter block has no closing --- line")
    try:
        front = yaml.safe_load(text[4:end])
    except yaml.YAMLError as error:
        raise ValueError(f"the front matter is unreadable YAML: {error}") from error
    if not isinstance(front, dict):
        raise ValueError("the front matter holds a list or a plain value where the fields belong")
    return front, text[end + 5:]


def read_skill(path: Path) -> WorkerType:
    """Reads one `SKILL.md`; the slug is the folder name and `description` reads as `when`."""
    front, body = front_matter(path.read_text())
    return WorkerType.model_validate({**front, "slug": path.parent.name, "skill": body.strip()})


def skill_text(front: dict, skill: str) -> str:
    """Returns `SKILL.md` text: `front` as YAML between `---` lines, then `skill`."""
    body = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=100)
    return "---\n" + body + "---\n" + skill.strip() + "\n"
