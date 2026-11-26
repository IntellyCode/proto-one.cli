import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.audio.name_gate import NameGate
from jarvis.bus import EventBus
from jarvis.contracts import (
    FieldFocused,
    FinalTranscript,
    ListeningChanged,
    OwnerTyped,
    TranscriptionChanged,
    TranscriptionToggleRequested,
)
from jarvis.contracts.literals import TranscriptionSource
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text

if TYPE_CHECKING:
    from jarvis.mac.text_field import TextField
    from jarvis.mac.text_insert import TextInsert
    from jarvis.mac.text_typer import TextTyper

TRANSCRIBE = (
    "Starts transcription: from the end of this reply everything the microphone hears is typed "
    "at {owner}'s cursor in the app in front, one piece at each pause, and you stop listening. "
    "His name brings you back, and his transcription key ends it. Call it, with no text, when he "
    "asks you to transcribe or take dictation into a field from now on."
)


class Transcription:
    """Transcription mode: every piece heard is typed at the owner's cursor while Jarvis is muted.

    The mode keeps the listening gate closed, so Jarvis counts as muted on screen and for the
    cues and the mute key, while `speech_in()` takes every utterance on the ordinary path. The
    turn controller hands each piece of a pause the mode covered to `take(words)`: a piece
    holding the owner's name by `gate`, in a sentence the foreground gate admits, ends the mode,
    opens the gate as the name does, pastes the words before the name and returns the index of
    the name's word, where his turn for System 1 starts; every other piece goes in with one
    trailing space, one piece after the other, and `take` returns None.

    Each piece goes into the field `typer.focus()` reports. A session is one field: a field
    other than the session's starts a new session, and the same field continues it. The piece
    goes in through `typer.insert`, after any selection, with the collection in front of it,
    and the collection clears. A piece that starts with a lowercase letter after a session piece
    ending in one full stop continues a sentence the transcriber split at the pause: Jarvis puts
    the latest piece, its full stop dropped, joined with the new piece, in place of the latest
    piece through `typer.replace`, while the caret sits right after that piece and no
    `OwnerTyped` or `FieldFocused` came since it went in. A piece with no field, where something
    other than text clearly holds the focus, joins the collection, which `typer.copy` puts on
    the clipboard whole. A piece that lands in a field brings the whole collection in ahead of
    it, whatever its age; a piece with words that collects and starts more than `collect_s`
    seconds after the previous piece with words ended starts a fresh collection and logs the
    discarded one at INFO, and a piece with no words leaves the collection and its timer as they
    are. The join runs where `TextField.replaces` says the field takes a text set in place.

    `enable(source)` starts the mode: the owner's key, and the tool while the gate is closed
    already, close the gate through `mute_for_transcription` and start at once; the tool on an
    open gate closes it through `request_mute` at the end of the current reply, and the mode
    starts as the gate closes. `disable(source)` ends it and returns the speech input to the
    muted path; `flush` then pastes the open utterance's words no piece carried and drops it,
    and an end by the key then puts the collection in at the cursor and clears it, keeping it on
    the clipboard where the focus is clearly no text. The gate stays closed. Each start and end
    publishes `TranscriptionChanged`. `run()` toggles the mode at each
    `TranscriptionToggleRequested`, ends it with source `unmute` at every opening of the gate
    and notes each `OwnerTyped` and `FieldFocused`. `tools()` returns System 1's `transcribe`,
    which starts the mode.
    """

    def __init__(
        self,
        bus: EventBus,
        listening: Callable[[], Any],
        speech_in: Callable[[], Any],
        typer: "TextTyper",
        flush: Callable[[], Awaitable[None]],
        gate: NameGate,
        collect_s: float,
        owner_label: str,
    ):
        self._bus = bus
        self._listening = listening
        self._speech_in = speech_in
        self._typer = typer
        self._flush = flush
        self._flushing: set[asyncio.Task[None]] = set()
        self._gate = gate
        self._collect_s = collect_s
        self._owner_label = owner_label
        self._on = False
        self._starting = False
        self._collection = ""
        self._collection_since = 0.0
        self._last_end_ts: float | None = None
        self._pasting: asyncio.Future[None] | None = None
        self._field: TextField | None = None
        self._last: TextInsert | None = None
        self._touched = False

    @property
    def on(self) -> bool:
        """Returns whether transcription mode is on."""
        return self._on

    def enable(self, source: TranscriptionSource):
        """Starts the mode, at once for the key and as the gate closes for the tool."""
        if self._on or self._starting:
            return
        if source == "tool" and not self._listening().muted:
            self._starting = True
            self._listening().request_mute("transcribe")
            return
        self._listening().mute_for_transcription()
        self._start(source)

    def disable(self, source: TranscriptionSource):
        """Ends the mode and returns the speech input to the muted path; the gate stays closed."""
        self._starting = False
        if not self._on:
            return
        self._on = False
        self._speech_in().set_transcribing(False)
        ending = asyncio.ensure_future(self._end(source == "key"))
        self._flushing.add(ending)
        ending.add_done_callback(self._flushing.discard)
        self._publish(source)

    def take(self, words: FinalTranscript) -> int | None:
        """Pastes the piece `words`, or wakes Jarvis at his name and returns its word's index."""
        hit = self._gate.match(words.tokens, "streaming")
        if hit is not None and self._speech_in().name_admitted(hit):
            index = next(
                (
                    position
                    for position, word in enumerate(words.words)
                    if (word.start_ts + word.end_ts) / 2 >= hit.start_ts
                ),
                0,
            )
            self._queue(" ".join(word.text for word in words.words[:index]), words)
            self._on = False
            self._speech_in().set_transcribing(False)
            self._publish("unmute")
            self._listening().name_heard()
            return index
        self._queue(words.text, words)
        return None

    def _queue(self, said: str, words: FinalTranscript):
        if not said.strip():
            return
        fresh = self._last_end_ts is None or words.t_start - self._last_end_ts > self._collect_s
        self._last_end_ts = words.t_end
        self._pasting = asyncio.ensure_future(
            self._paste_after(self._pasting, f"{said.strip()} ", fresh, words.t_start)
        )

    async def run(self):
        """Toggles the mode at the owner's key, follows the gate and notes the owner's input."""
        subscription = self._bus.subscribe(
            TranscriptionToggleRequested, ListeningChanged, OwnerTyped, FieldFocused
        )
        try:
            async for event in subscription:
                match event:
                    case TranscriptionToggleRequested():
                        if self._on:
                            self.disable("key")
                        else:
                            self.enable("key")
                    case ListeningChanged(muted=True, reason="transcribe") if self._starting:
                        self._start("tool")
                    case ListeningChanged(muted=False):
                        self.disable("unmute")
                    case OwnerTyped() | FieldFocused():
                        self._touched = True
        finally:
            subscription.close()

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding System 1's `transcribe`."""

        async def transcribe(args: dict[str, Any]) -> dict[str, Any]:
            self.enable("tool")
            return text("Transcription starts as this reply ends; the reply ends here.")

        return [
            tool("transcribe", TRANSCRIBE.format(owner=self._owner_label), EMPTY_SCHEMA)(
                transcribe
            )
        ]

    async def _end(self, insert: bool):
        await self._flush()
        if insert:
            self._pasting = asyncio.ensure_future(self._insert_after(self._pasting))

    async def _insert_after(self, previous: asyncio.Future[None] | None):
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        if not self._collection:
            return
        try:
            await self._put("")
        except Exception as error:
            logger.warning("Transcription collection insert failed: {}", error)

    def _start(self, source: TranscriptionSource):
        self._starting = False
        self._on = True
        self._speech_in().set_transcribing(True)
        self._publish(source)

    async def _paste_after(
        self, previous: asyncio.Future[None] | None, typed: str, fresh: bool, start: float
    ):
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        try:
            if await self._put(typed):
                return
            if fresh and self._collection:
                logger.info(
                    "Transcription drops a collection of {} characters, {:.0f} s old",
                    len(self._collection),
                    start - self._collection_since,
                )
                self._collection = ""
            if not self._collection:
                self._collection_since = start
            self._collection += typed
            await self._typer.copy(self._collection)
        except Exception as error:
            logger.warning("Transcription paste failed: {}", error)
            return
        logger.info("Transcription collects {} characters", len(self._collection))

    async def _put(self, typed: str) -> bool:
        field = await self._typer.focus()
        if field is None:
            return False
        if field != self._field:
            self._field, self._last = field, None
            logger.info("Transcription starts a session in {}", field.app)
        joined = self._joined(typed) if field.replaces else None
        self._touched = False
        if joined is not None:
            edit = await self._typer.replace(self._last, joined)
            if edit is not None:
                self._last = edit
                logger.info("Transcription joins {} characters to its last piece", len(typed))
                return True
        text = self._collection + typed
        insert = await self._typer.insert(field, text)
        if insert is None:
            return False
        self._last = insert
        logger.info(
            "Transcription pasted {} characters after {} collected",
            len(typed),
            len(self._collection),
        )
        self._collection = ""
        return True

    def _joined(self, typed: str) -> str | None:
        last = self._last
        if last is None or self._collection or self._touched or not typed[:1].islower():
            return None
        said = last.text.rstrip()
        if not said.endswith(".") or said.endswith(".."):
            return None
        return f"{said[:-1]} {typed}"

    def _publish(self, source: TranscriptionSource):
        logger.info("Transcription {} by {}", "on" if self._on else "off", source)
        self._bus.publish(TranscriptionChanged(ts=time.time(), on=self._on, source=source))
