import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jarvis.bus.event_bus import EventBus
from jarvis.contracts.events.field_focused import FieldFocused
from jarvis.contracts.events.mute_toggle_requested import MuteToggleRequested
from jarvis.contracts.events.owner_typed import OwnerTyped
from jarvis.contracts.events.stop_requested import StopRequested
from jarvis.contracts.events.transcription_changed import TranscriptionChanged
from jarvis.contracts.events.transcription_toggle_requested import TranscriptionToggleRequested
from jarvis.helpers import Helper
from jarvis.helpers.helper_error import HelperError
from jarvis.hotkeys.key_combo import KeyCombo

TAP_ACCESS = (
    "Input Monitoring is off for the terminal app that runs the assistant, so transcription "
    "reads the owner's typing through the caret alone; the owner turns it on in System "
    "Settings, Privacy & Security, Input Monitoring, and it takes effect when transcription "
    "next turns on."
)


class GlobalKeys:
    """Runs the hot-key helper and turns its key events into bus events.

    `keys` maps each key's name to its combination. The helper registers them through Carbon and
    reports `{"key": name}` per press: `interrupt` publishes `StopRequested` with source `hotkey`,
    `mute` publishes `MuteToggleRequested` and `transcribe` publishes
    `TranscriptionToggleRequested`. The helper's key tap reports `{"tap": kind}`: `typed`
    publishes `OwnerTyped`, `paste` publishes `OwnerTyped` with `paste` set, and `focus`
    publishes `FieldFocused`; each tap event logs at INFO while transcription is on
    (`Key tap: typed|paste|focus`) and at DEBUG otherwise. A key whose registration status
    differs from `noErr` logs a WARNING naming the key and the status. The ready line carries
    `tap` and `access`, and one INFO per helper start reads `Key tap: on, Input Monitoring
    granted` (or `off`, `missing`). The first time transcription turns on (`TranscriptionChanged`
    with `on`) while Input Monitoring is missing, `GlobalKeys` sends the helper
    `{"tap": "request"}`; the helper requests Input Monitoring, which shows the system prompt
    once, and recreates the tap. The helper answers `{"access": {"tap", "prompted", "granted"}}`:
    `prompted` logs one INFO, and a tap still `off` logs one WARNING per helper run. `start`
    launches the helper in the background and returns at once; when the helper fails to start,
    one ERROR is logged, `on_failed(text)` is called and Jarvis runs on without keys. The helper
    restarts when it dies, within the toolkit's budget, and `on_failed` is called when the
    budget ends. `close` waits for the start to finish, then ends the helper; later calls
    return. The helper's stderr goes to `log_path`.
    """

    def __init__(
        self,
        bus: EventBus,
        keys: dict[str, str],
        log_path: Path,
        on_failed: Callable[[str], None],
        helper_factory: Callable[..., Helper] = Helper,
    ) -> None:
        self._bus = bus
        self._keys = keys
        self._log_path = log_path
        self._on_failed = on_failed
        self._helper_factory = helper_factory
        self._helper: Helper | None = None
        self._starting: asyncio.Task[None] | None = None
        self._watching: asyncio.Task[None] | None = None
        self._tap_on = True
        self._granted = True
        self._requested = False
        self._transcribing = False
        self._warned = False

    async def start(self) -> None:
        """Launches the helper in the background and returns."""
        specs = []
        for name, text in self._keys.items():
            combo = KeyCombo.parse(text)
            specs.append({"name": name, "modifiers": combo.modifiers, "code": combo.code})
        self._helper = self._helper_factory(
            name="hot-key",
            module="jarvis.hotkeys.hotkey_host",
            spec={"keys": specs},
            log_path=self._log_path,
            on_ready=self._ready,
            on_failed=self._on_failed,
            on_event=self._event,
        )
        self._starting = asyncio.create_task(self._launch(self._helper), name="global_keys")
        self._watching = asyncio.create_task(self._watch(), name="global_keys_transcription")

    async def close(self) -> None:
        """Waits for the start to finish and ends the helper; later calls return."""
        helper, self._helper = self._helper, None
        if helper is None:
            return
        self._watching.cancel()
        await self._starting
        await asyncio.to_thread(helper.close)

    async def _launch(self, helper: Helper) -> None:
        try:
            await asyncio.to_thread(helper.start)
        except HelperError as error:
            logger.error("Global keys failed to start: {}", error)
            self._on_failed(str(error))

    async def _watch(self) -> None:
        subscription = self._bus.subscribe(TranscriptionChanged)
        try:
            async for event in subscription:
                self._transcribing = event.on
                if event.on and not self._granted and not self._requested and self._helper:
                    self._requested = True
                    self._helper.send({"tap": "request"})
        finally:
            subscription.close()

    def _ready(self, payload: dict[str, Any]) -> None:
        if payload["handler"] != "noErr":
            logger.warning("Global keys handler status {}", payload["handler"])
        for name, status in payload["keys"].items():
            if status != "noErr":
                logger.warning("Global key {} registered with status {}", name, status)
        self._tap_on = payload["tap"] == "on"
        self._granted = payload["access"] == "granted"
        self._requested = False
        self._warned = False
        logger.info(
            "Key tap: {}, Input Monitoring {}", "on" if self._tap_on else "off", payload["access"]
        )

    def _event(self, payload: dict[str, Any]) -> None:
        if "tap" in payload:
            logger.log("INFO" if self._transcribing else "DEBUG", "Key tap: {}", payload["tap"])
        match payload:
            case {"key": "interrupt"}:
                self._bus.publish_threadsafe(StopRequested(ts=time.time(), source="hotkey"))
            case {"key": "mute"}:
                self._bus.publish_threadsafe(MuteToggleRequested(ts=time.time()))
            case {"key": "transcribe"}:
                self._bus.publish_threadsafe(TranscriptionToggleRequested(ts=time.time()))
            case {"tap": "typed" | "paste" as kind}:
                self._bus.publish_threadsafe(OwnerTyped(ts=time.time(), paste=kind == "paste"))
            case {"tap": "focus"}:
                self._bus.publish_threadsafe(FieldFocused(ts=time.time()))
            case {"access": {"tap": tap, "prompted": prompted, "granted": granted}}:
                self._tap_on = tap == "on"
                self._granted = granted
                if prompted:
                    logger.info("Input Monitoring requested: the system prompt is showing")
                if not self._tap_on and not self._warned:
                    self._warned = True
                    logger.warning("The key tap is off: {}", TAP_ACCESS)
            case other:
                logger.warning("Global keys reported an unknown event {!r}", other)
