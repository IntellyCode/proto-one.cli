import json
from pathlib import Path

import yaml
from loguru import logger

BUNDLED_PLUGIN = Path(__file__).parents[3] / "plugin"
SKILLS_HEADING = (
    "## Your skills\n"
    "The skills of Jarvis and of the owner, one line each as `<plugin>:<skill>: <description>`. "
    "When a task fits a skill, load it with the Skill tool."
)


class Skills:
    """The skills a session loads: the plugin bundled with Jarvis and the owner's plugin.

    Each plugin root holds a `skills` folder; `bundled_root` is `plugin/` in the repository and
    `owner_root` is the owner's optional `skills.owner_plugin_dir`. A plugin's name is the `name`
    of its `.claude-plugin/plugin.json`, or its folder's name when it has no manifest. `plugins`
    lists the plugin roots a session loads; `listing` names the skills for a prompt;
    `log_loaded` writes one INFO line with the plugin roots and the skills of that listing.
    """

    def __init__(self, bundled_root: Path, owner_root: Path | None):
        self._bundled_root = bundled_root
        self._owner_root = owner_root

    def plugins(self) -> list[Path]:
        """Returns the bundled plugin root and the owner's plugin root, each when it exists."""
        return [root for root in (self._bundled_root, self._owner_root) if _exists(root)]

    def listing(self) -> str | None:
        """Returns "## Your skills" with one `<plugin>:<skill>: <description>` line per skill.

        Each skill is a folder of a plugin's `skills` folder that holds a `SKILL.md`; the name and
        the description come from its front matter. Returns None while no skill is listed.
        """
        lines = [f"- {skill}: {description}" for skill, description in self._skills()]
        return f"{SKILLS_HEADING}\n\n" + "\n".join(lines) if lines else None

    def log_loaded(self) -> None:
        """Writes one INFO line naming the plugin roots and the `<plugin>:<skill>` names loaded."""
        roots = ", ".join(str(root) for root in self.plugins())
        names = ", ".join(skill for skill, _ in self._skills())
        logger.info("Skills loaded: {} (plugin roots: {})", names, roots)

    def _skills(self) -> list[tuple[str, str]]:
        skills = []
        for root in self.plugins():
            plugin = _plugin_name(root)
            for skill_file in sorted((root / "skills").glob("*/SKILL.md")):
                meta = _front_matter(skill_file)
                name, description = meta.get("name"), meta.get("description")
                if isinstance(name, str) and isinstance(description, str):
                    skills.append((f"{plugin}:{name}", " ".join(description.split())))
                else:
                    logger.debug("Skill skipped: file={} reason=no name or description", skill_file)
        return skills


def _exists(root: Path | None) -> bool:
    return root is not None and root.is_dir()


def _plugin_name(root: Path) -> str:
    manifest = root / ".claude-plugin" / "plugin.json"
    if manifest.is_file():
        name = json.loads(manifest.read_text(encoding="utf-8")).get("name")
        if isinstance(name, str):
            return name
    return root.name


def _front_matter(skill_file: Path) -> dict:
    parts = skill_file.read_text(encoding="utf-8").split("---", 2)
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
