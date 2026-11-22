import hashlib
from pathlib import Path

import yaml
from loguru import logger

from jarvis.character.probe_set import ProbeSet
from jarvis.config import JarvisConfig
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.one_shot import OneShot

HEADER = "# Probe set of core.md sha256 {sha}\n"


def probe_header(core_source: str) -> str:
    """Returns the first line of the probe file that fits the essay `core_source`."""
    return HEADER.format(sha=hashlib.sha256(core_source.encode()).hexdigest())


class ProbeWriter:
    """Writes `config/personality/probes.yaml`, the probe set that fits the `core.md` essay.

    The file opens with the line `# Probe set of core.md sha256 <hex>`, the hash of the essay as
    written. `write` keeps a file whose first line names the current hash; any other file gets a
    new set from one Sonnet query at effort medium, role `personality`, through
    `probe_write.md`, parsed into a `ProbeSet` and written as YAML below the header.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        core: CoreCharacter,
        config: JarvisConfig,
    ) -> None:
        self._core = core
        self._path = config.paths.config_dir / "personality" / "probes.yaml"
        self._ask = OneShot(
            gateway,
            "personality",
            lambda: prompts.file("probe_write"),
            (config.paths.data_dir / "run" / "personality").resolve(),
            config.character.seed_budget_usd,
            "medium",
        )

    @property
    def path(self) -> Path:
        """Returns the path of the probe file."""
        return self._path

    async def write(self) -> bool:
        """Writes the probe set when the file is absent or names another hash.

        Returns:
            Whether a new probe set was written.
        """
        header = probe_header(self._core.source())
        sha = header.split()[-1]
        if self._path.exists() and self._path.read_text().startswith(header):
            return False
        reply, _ = await self._ask.ask(
            f"core.md:\n{self._core.text()}", ProbeSet, f"probes-{sha[:12]}"
        )
        body = yaml.safe_dump(
            reply.model_dump(), sort_keys=False, allow_unicode=True, width=100
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(header + body)
        logger.info("Wrote the probe set of core.md to {}", self._path)
        return True
