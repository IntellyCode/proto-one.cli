from jarvis.app.app_parts import AppParts
from jarvis.config import JarvisConfig
from jarvis.mac import Mac
from jarvis.sdk.read_check import ReadCheck
from jarvis.skills.skills import BUNDLED_PLUGIN, Skills

CALLER = "jarvis"


class ToolsBuilder:
    """Builds the hands of a run: the Mac part and the owner's skills.

    The Mac part's sends take a `confirm` code; it reads and writes by one `ReadCheck`
    on Jarvis's root, its workspace and the deny list, with both as its write folders under
    `claude.permissions: auto` and none under `safe`, and names `jarvis` as the caller of every
    tool call. `Skills` holds the bundled plugin and the owner's plugin root (`owner_plugin_dir`).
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

        writes = (
            [paths.wiki_dir, paths.workspace_dir] if config.claude.permissions == "auto" else []
        )
        check = ReadCheck(
            [paths.wiki_dir, paths.workspace_dir],
            parts.policy.deny(),
            paths.data_dir / "run" / "responder",
            writes,
        )

        async def present() -> str:
            return ""

        config_dir = config.claude.config_dir
        chrome_env = {"CLAUDE_CONFIG_DIR": str(config_dir)} if config_dir else {}
        parts.mac = Mac(
            config.automation,
            parts.owner.label,
            parts.time_sense.parse,
            parts.time_sense.local,
            queue_name=f"{config.listen.name} queue",
            queue_file=paths.data_dir / "music_queue.json",
            absence=present,
            readable=check.reason,
            writable=check.write_reason,
            task=lambda: CALLER,
            chrome_env=chrome_env,
        )
        parts.skills = Skills(BUNDLED_PLUGIN, config.owner_plugin_dir)
