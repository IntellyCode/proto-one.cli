import asyncio
import time
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import (
    ListeningChanged,
    TranscriptionChanged,
    TranscriptionToggleRequested,
    VadFrame,
)
from jarvis.contracts.literals import TranscriptionSource

if TYPE_CHECKING:
    from jarvis.badge import TranscriptionBadge
    from jarvis.mac.text_typer import TextTyper


class Transcription:
    """Transcription mode: one recording from the owner's key to his next press, pasted once.

    `enable` closes the listening gate through `mute_for_transcription`, starts a dictation in
    the speech input and shows the badge recording; while the mode is on, each `VadFrame` sends
    its level to the badge. `disable` ends the mode at once and finishes in the background: the
    badge shows the last pass, the speech input returns the recording's text, and that text goes
    on the clipboard and in with one Command-V through `typer.paste`, wherever the focus is; the
    text stays on the clipboard and the badge settles and hides, unless a newer recording has
    started, whose badge stays. A recording with no words pastes nothing. The gate stays closed.
    Each start and end publishes `TranscriptionChanged`. `run()`
    starts the badge's helper, toggles the mode at each `TranscriptionToggleRequested`, ends it
    with source `unmute` at every opening of the gate, feeds the badge, and closes the helper as
    it ends.
    """

    def __init__(
        self,
        bus: EventBus,
        listening: Callable[[], Any],
        speech_in: Callable[[], Any],
        typer: "TextTyper",
        badge: "TranscriptionBadge | None" = None,
    ):
        self._bus = bus
        self._listening = listening
        self._speech_in = speech_in
        self._typer = typer
        self._badge = badge
        self._on = False
        self._run = 0
        self._finishing: set[asyncio.Task[None]] = set()

    @property
    def on(self) -> bool:
        """Returns whether a recording runs."""
        return self._on

    def enable(self, source: TranscriptionSource):
        """Starts a recording."""
        if self._on:
            return
        self._listening().mute_for_transcription()
        self._speech_in().start_dictation()
        self._on = True
        self._run += 1
        self._show("recording")
        self._publish(source)

    def disable(self, source: TranscriptionSource):
        """Ends the recording and pastes its text in the background."""
        if not self._on:
            return
        self._on = False
        self._show("finishing")
        task = asyncio.ensure_future(self._finish(self._run, self._speech_in().finish_dictation()))
        self._finishing.add(task)
        task.add_done_callback(self._finishing.discard)
        self._publish(source)

    async def run(self):
        """Toggles the mode at the owner's key, follows the gate and feeds the badge."""
        if self._badge is not None:
            self._badge.start()
        subscription = self._bus.subscribe(TranscriptionToggleRequested, ListeningChanged, VadFrame)
        try:
            async for event in subscription:
                match event:
                    case TranscriptionToggleRequested():
                        if self._on:
                            self.disable("key")
                        else:
                            self.enable("key")
                    case ListeningChanged(muted=False):
                        self.disable("unmute")
                    case VadFrame(rms=rms) if self._on and self._badge is not None:
                        self._badge.level(rms)
        finally:
            subscription.close()
            if self._badge is not None:
                self._badge.close()

    async def _finish(self, run: int, pending: Coroutine[Any, Any, str]):
        try:
            text = await pending
            if text.strip():
                await self._typer.paste(text)
            logger.info("Transcription pasted {} characters", len(text))
        except Exception as error:
            logger.warning("Transcription finish failed: {}", error)
            self._show_final(run, "hidden")
            return
        self._show_final(run, "pasted")

    def _show_final(self, run: int, state: str):
        if run == self._run:
            self._show(state)

    def _show(self, state: str):
        if self._badge is not None:
            self._badge.state(state)

    def _publish(self, source: TranscriptionSource):
        logger.info("Transcription {} by {}", "on" if self._on else "off", source)
        self._bus.publish(TranscriptionChanged(ts=time.time(), on=self._on, source=source))
