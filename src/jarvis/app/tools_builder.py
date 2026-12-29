from jarvis.app.app_parts import AppParts
from jarvis.config import JarvisConfig
from jarvis.mac import Mac
from jarvis.skills.skills import BUNDLED_PLUGIN, Skills


class ToolsBuilder:
    """Builds the hands of a run: the Mac part and the owner's skills.

    The Mac part's sends take a `confirm` code; it reads and writes by the run's `Access`. Chrome
    opens only under `claude.permissions: auto`. `Skills` holds the bundled plugin and the
    owner's plugin root (`owner_plugin_dir`).
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def build(self, parts: AppParts):
        """Sets the Mac part and the skills.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` set.
        """
        config = self._config
        paths = config.paths

        config_dir = config.claude.config_dir
        chrome_env = {"CLAUDE_CONFIG_DIR": str(config_dir)} if config_dir else {}
        automation = config.automation
        if config.claude.permissions == "safe":
            automation = automation.model_copy(update={"chrome": False})
        parts.mac = Mac(
            automation,
            parts.owner.label,
            parts.time_sense.parse,
            parts.time_sense.local,
            queue_name=f"{config.listen.name} queue",
            queue_file=paths.data_dir / "music_queue.json",
            readable=parts.access.read_reason,
            writable=parts.access.write_reason,
            chrome_env=chrome_env,
        )
        parts.skills = Skills(BUNDLED_PLUGIN, config.owner_plugin_dir)
