import time

from jarvis.app.app_parts import AppParts
from jarvis.app.status_proposal import status_proposal
from jarvis.brain.approval_gate import ApprovalGate
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.config import JarvisConfig
from jarvis.mac import Mac
from jarvis.sdk.read_check import ReadCheck
from jarvis.skills.skills import Skills

CALLER = "jarvis"
OUTCOME_EXPIRY_S = 1800.0


class ToolsBuilder:
    """Builds the hands of a run: the send gate, the Mac part and the owner's skills.

    The gate reports each send's outcome to System 1 as a status proposal through the turn
    controller. The Mac part stages its sends through the gate, reads and writes by one
    `ReadCheck` on Jarvis's root and deny list, with `responder.write_folders` as its write folders
    under `claude.permissions: auto` and none under `safe`, and names `jarvis` as the caller of
    every tool call. `Skills` holds the owner's plugin root `skills.owner_plugin_dir`.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def build(self, parts: AppParts):
        """Sets the approval gate, the Mac part and the skills.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` set.
        """
        config = self._config
        paths = config.paths

        async def report(line: str):
            await parts.controller.propose_speech(
                status_proposal(line, time.time(), OUTCOME_EXPIRY_S)
            )

        parts.gate = ApprovalGate(OwnerTurn(parts.memory.turns), parts.owner.label, report)
        writes = config.responder.write_folders if config.claude.permissions == "auto" else []
        check = ReadCheck(
            [paths.wiki_dir], parts.policy.deny(), paths.data_dir / "run" / "responder", writes
        )

        async def present() -> str:
            return ""

        parts.mac = Mac(
            config.automation,
            parts.owner.label,
            parts.time_sense.parse,
            parts.time_sense.local,
            parts.gate.stage,
            queue_name=f"{config.listen.name} queue",
            queue_file=paths.data_dir / "music_queue.json",
            absence=present,
            readable=check.reason,
            writable=check.write_reason,
            task=lambda: CALLER,
        )
        parts.skills = Skills(config.skills.owner_plugin_dir)
