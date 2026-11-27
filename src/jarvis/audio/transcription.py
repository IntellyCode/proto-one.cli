import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.audio.name_gate import NameGate
from jarvis.audio.sentence_count import ends_in_stop
from jarvis.bus import EventBus
from jarvis.contracts import (
    FinalTranscript,
    ListeningChanged,
    TranscriptionChanged,
    TranscriptionToggleRequested,
)
from jarvis.contracts.literals import TranscriptionSource
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, text

if TYPE_CHECKING:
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

    Each piece goes into the field `typer.focus()` reports, through `typer.insert`, after any
    selection, with the collection in front of it, and the collection clears. A piece that ends
    in exactly one full stop (`ends_in_stop`; "?", "!", "..." and abbreviations stay as written)
    goes in without it, and the full stop is held: the next piece writes it, after a single space
    where that piece starts with a lowercase letter (the transcriber split one sentence at a
    pause) and in front of a space everywhere else. A piece that stays as written goes in with
    one trailing space. The held full stop is written once, by the next piece or where the mode
    ends: it goes in at the cursor, or at the end of the collection. A piece with no field,
    where something other than text clearly holds the focus, joins the collection, which
    `typer.copy` puts on the clipboard whole. A piece that lands in a field brings the whole
    collection in ahead of it, whatever its age; a piece with words that collects and starts
    more than `collect_s` seconds after the previous piece with words ended starts a fresh
    collection and logs the discarded one at INFO, and a piece with no words leaves the
    collection and its timer as they are.

    `enable(source)` starts the mode: the owner's key, and the tool while the gate is closed
    already, close the gate through `mute_for_transcription` and start at once; the tool on an
    open gate closes it through `request_mute` at the end of the current reply, and the mode
    starts as the gate closes. `disable(source)` ends it and returns the speech input to the
    muted path; `flush` then pastes the open utterance's words no piece carried and drops it,
    the held full stop goes in, and an end by the key then puts the collection in at the cursor
    and clears it, keeping it on the clipboard where the focus is clearly no text. The gate
    stays closed. Each start and end publishes `TranscriptionChanged`. `run()` toggles the mode
    at each `TranscriptionToggleRequested` and ends it with source `unmute` at every opening of
    the gate. `tools()` returns System 1's `transcribe`, which starts the mode.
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
        self._held = False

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
            self._pasting = asyncio.ensure_future(self._close_after(self._pasting, False))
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
            self._paste_after(self._pasting, said.strip(), fresh, words.t_start)
        )

    async def run(self):
        """Toggles the mode at the owner's key, follows the gate and notes the owner's input."""
        subscription = self._bus.subscribe(
            TranscriptionToggleRequested, ListeningChanged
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
        self._pasting = asyncio.ensure_future(self._close_after(self._pasting, insert))

    async def _close_after(self, previous: asyncio.Future[None] | None, insert: bool):
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        held, self._held = self._held, False
        try:
            if held and self._collection:
                self._collection += "."
                await self._typer.copy(self._collection)
            elif held:
                await self._put(".")
            if insert and self._collection:
                await self._put("")
        except Exception as error:
            logger.warning("Transcription close failed: {}", error)

    def _start(self, source: TranscriptionSource):
        self._starting = False
        self._on = True
        self._speech_in().set_transcribing(True)
        self._publish(source)

    async def _paste_after(
        self, previous: asyncio.Future[None] | None, said: str, fresh: bool, start: float
    ):
        if previous is not None:
            await asyncio.gather(previous, return_exceptions=True)
        try:
            typed, held = self._spoken(said)
            if await self._put(typed):
                self._held = held
                return
            if fresh and self._collection:
                logger.info(
                    "Transcription drops a collection of {} characters, {:.0f} s old",
                    len(self._collection),
                    start - self._collection_since,
                )
                self._collection, self._held = "", False
                typed, held = self._spoken(said)
            if not self._collection:
                self._collection_since = start
            self._collection += typed
            self._held = held
            await self._typer.copy(self._collection)
        except Exception as error:
            logger.warning("Transcription paste failed: {}", error)
            return
        logger.info("Transcription collects {} characters", len(self._collection))

    def _spoken(self, said: str) -> tuple[str, bool]:
        """Returns the text `said` writes, the held full stop in front, and whether it holds one."""
        prefix = ""
        if self._held:
            prefix = " " if said[:1].islower() else ". "
        if ends_in_stop(said):
            return prefix + said[:-1], True
        return f"{prefix}{said} ", False

    async def _put(self, typed: str) -> bool:
        field = await self._typer.focus()
        if field is None:
            return False
        insert = await self._typer.insert(field, self._collection + typed)
        if insert is None:
            return False
        logger.info(
            "Transcription pasted {} characters after {} collected",
            len(typed),
            len(self._collection),
        )
        self._collection = ""
        return True

    def _publish(self, source: TranscriptionSource):
        logger.info("Transcription {} by {}", "on" if self._on else "off", source)
        self._bus.publish(TranscriptionChanged(ts=time.time(), on=self._on, source=source))
