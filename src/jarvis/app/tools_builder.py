from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.config import JarvisConfig
from jarvis.mac import Mac
from jarvis.machine.machine import Machine
from jarvis.skills.skills import BUNDLED_PLUGIN, Skills


class ToolsBuilder:
    """Builds the hands of a run: the Mac part and the owner's skills.

    The Mac part types and copies through the machine's typer and clipboard; a computer without a
    typer starts without the Mail and screen tools, and one without a clipboard without the WhatsApp
    tools. The Mac part's sends take a `confirm` code; it reads and writes by the run's `Access`.
    Chrome opens only under `claude.permissions: auto`. `Skills` holds the bundled plugin and the
    owner's plugin root (`owner_plugin_dir`).
    """

    def __init__(self, config: JarvisConfig, machine: Machine):
        self._config = config
        self._machine = machine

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
        safe = config.claude.permissions == "safe"
        if safe:
            automation = automation.model_copy(update={"chrome": False})
        machine = self._machine
        lacking = [
            *(("mail", "screen") if machine.typer is None else ()),
            *(("whatsapp",) if machine.clipboard is None else ()),
        ]
        if off := [area for area in lacking if getattr(automation, area)]:
            logger.warning("Jarvis starts without the {} tools", ", ".join(off))
            automation = automation.model_copy(update=dict.fromkeys(off, False))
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
            typer=machine.typer,
            clipboard=machine.clipboard,
            safe=safe,
        )
        parts.skills = Skills(BUNDLED_PLUGIN, config.owner_plugin_dir)
