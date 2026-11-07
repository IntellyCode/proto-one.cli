from loguru import logger

from jarvis.config.bridge_config import BridgeConfig
from jarvis.contracts import BridgePort, BridgeSnapshot, FaceSourcePort, PartialTranscript
from jarvis.turns.prefetch_policy import PrefetchPolicy
from jarvis.turns.turn_recorder import TurnRecorder


class BridgeFeed:
    """Hands the bridge the owner's words: each due partial ahead, the final words at commit.

    A snapshot holds the words, the last two turns and the latest gaze and activity.
    """

    def __init__(
        self,
        config: BridgeConfig,
        bridge: BridgePort,
        faces: FaceSourcePort | None,
        recorder: TurnRecorder,
    ):
        self._prefetch = PrefetchPolicy(config)
        self._bridge = bridge
        self._faces = faces
        self._recorder = recorder

    def offer(self, partial: PartialTranscript, now: float, paused: bool):
        """Prefetches a line for `partial` when the prefetch policy is due."""
        if self._prefetch.due(partial.text, now, paused):
            logger.debug("Bridge prefetch on {} words", len(partial.text.split()))
            self._bridge.prefetch(self._snapshot(partial.text, partial.ts))

    async def floor(self, text: str, ts: float) -> str | None:
        """Returns the line that takes the floor for the owner's final words `text` at `ts`."""
        return await self._bridge.take(self._snapshot(text, ts))

    async def lost(self, text: str, ts: float) -> str | None:
        """Returns a line saying the reply to the owner's `text` at `ts` lost its thread."""
        return await self._bridge.lost(self._snapshot(text, ts))

    def answered(self, line: str | None) -> bool:
        """Returns whether `line`, a taken line, is the whole reply to a social turn."""
        return self._bridge.answered(line)

    def _snapshot(self, text: str, ts: float) -> BridgeSnapshot:
        human = self._faces.latest_state() if self._faces is not None else None
        return BridgeSnapshot(
            partial_text=text,
            partial_ts=ts,
            last_turns=self._recorder.recent,
            gaze=human.attention if human is not None else None,
            activity=human.activity if human is not None else None,
            memory_hint="",
        )
