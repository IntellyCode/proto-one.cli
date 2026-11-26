from pathlib import Path

import yaml

SKILLS_HEADING = (
    "## Your skills\n"
    "The owner's skills, one line each as `plugins:<name>: <description>`. When a task fits a "
    "skill, load it with the Skill tool."
)


class Skills:
    """The owner's skills: the `skills` folder of his Claude Code plugin root `owner_root`.

    `plugins` lists the plugin root a session loads; `listing` names the skills for a prompt.
    """

    def __init__(self, owner_root: Path | None):
        self._owner_root = owner_root

    def plugins(self) -> list[Path]:
        """Returns the owner's plugin root when it exists."""
        if self._owner_root is not None and self._owner_root.is_dir():
            return [self._owner_root]
        return []

    def listing(self) -> str | None:
        """Returns "## Your skills" with one `plugins:<name>: <description>` line per skill.

        Each skill is a folder of the `skills` folder that holds a `SKILL.md`; the name and the
        description come from its front matter. Returns None while no skill is listed.
        """
        if self._owner_root is None:
            return None
        lines = []
        for skill_file in sorted((self._owner_root / "skills").glob("*/SKILL.md")):
            meta = _front_matter(skill_file)
            name, description = meta.get("name"), meta.get("description")
            if isinstance(name, str) and isinstance(description, str):
                lines.append(f"- plugins:{name}: {' '.join(description.split())}")
        return f"{SKILLS_HEADING}\n\n" + "\n".join(lines) if lines else None


def _front_matter(skill_file: Path) -> dict:
    parts = skill_file.read_text().split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        return {}
    try:
        meta = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        meta = _plain_fields(parts[1])
    return meta if isinstance(meta, dict) else {}


def _plain_fields(block: str) -> dict:
    """Reads `key: value` lines, the value being the rest of the line after the first colon."""
    fields: dict[str, str] = {}
    for line in block.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and not line.startswith((" ", "\t")):
            fields[key.strip()] = value.strip().strip("\"'")
    return fields
