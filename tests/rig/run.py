"""One run of the real app, driven by voice and keyboard and watched from outside."""

import asyncio
import io
import sqlite3
import time
from types import SimpleNamespace

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.plain_text import PlainTextOutput

from jarvis.app import JarvisApp
from tests.rig.computer import computer
from tests.rig.room import BLOCK, RATE, Room

PATIENCE_S = 8.0
QUIT_S = 12.0


class Run:
    """An async context manager over one `JarvisApp`; leaving it quits with Ctrl-D.

    `code` holds the exit code once the app ended.
    """

    def __init__(self, rig, config, mode: str):
        self.claude, self.mac, self._config, self._mode = rig.claude, rig.mac, config, mode
        self._machine = rig.machine or computer(config)
        self._gates = rig.gates
        self.room = Room(rig.voices)
        self.code: int | None = None
        self._out = io.StringIO()

    async def __aenter__(self):
        self._pipe_context = create_pipe_input()
        self._pipe = self._pipe_context.__enter__()
        self._session = create_app_session(input=self._pipe, output=PlainTextOutput(self._out))
        self._session.__enter__()
        app = JarvisApp(
            self._config,
            self._mode,
            self._machine,
            input_stream=self.room.microphone,
            output_stream=self.room.loudspeaker,
        )
        self.app = asyncio.create_task(app.run())
        self._card = asyncio.create_task(self.room.run())
        ready = (lambda: self.room.blocks > 9) if self._mode == "voice" else self._mind_open
        try:
            await self.until(ready)
        except BaseException as error:
            await self.__aexit__(type(error), error, None)
            raise
        return self

    async def __aexit__(self, kind, error, trace):
        try:
            if not self.app.done():
                self._pipe.send_text("\x04")
            done, _ = await asyncio.wait([self.app], timeout=QUIT_S)
            if not done:
                self.app.cancel()
                await asyncio.gather(self.app, return_exceptions=True)
                if kind is None:
                    raise AssertionError("Jarvis kept running after Ctrl-D")
            elif kind is None:
                self.code = self.app.result()
        finally:
            self._card.cancel()
            self._session.__exit__(None, None, None)
            self._pipe_context.__exit__(None, None, None)

    def _mind_open(self) -> bool:
        return any(client.kind == "system1" for client in self.claude.clients)

    def say(self, text: str, after: float = 0.0):
        """Speaks `text` into the room, after `after` seconds of silence."""
        self.room.pause(after)
        self.room.say(text)

    def type(self, line: str):
        """Enters a line."""
        self._pipe.send_text(line + "\r")

    def stop(self):
        """The stop key: an empty line."""
        self._pipe.send_text("\r")

    def mute(self, muted: bool = True):
        """The owner's mute switch."""
        self._gates[-1].set_owner_muted(muted)

    @property
    def screen(self) -> str:
        """The text the terminal showed."""
        return self._out.getvalue()

    @property
    def heard(self) -> str:
        """The words the speaker played."""
        return " ".join(self.room.heard)

    async def until(self, condition, patience: float = PATIENCE_S):
        """Waits for `condition()` to hold while the app runs."""
        end = time.monotonic() + patience
        while not condition():
            if self.app.done():
                raise AssertionError(f"Jarvis ended: {self.app.result()}")
            if time.monotonic() > end:
                raise AssertionError(
                    f"waited {patience} s; turns={self.records()} heard={self.heard!r} "
                    f"asked={[q.prompt for q in self.claude.asked()]} "
                    f"results={self.claude.results} screen={self.screen[-800:]!r}"
                )
            await asyncio.sleep(0.01)

    async def silence(self, seconds: float):
        """Waits until the room has heard the queued words and then `seconds` of silence."""
        await self.until(lambda: not self.room.talking)
        end = self.room.blocks + round(seconds * RATE / BLOCK)
        await self.until(lambda: self.room.blocks >= end)

    async def turns_reach(self, count: int, patience: float = PATIENCE_S):
        """Waits for `count` stored turns."""
        await self.until(lambda: len(self.turns()) >= count, patience)

    async def quiet(self):
        """Waits until the speaker has played everything."""
        silent_since = SimpleNamespace(block=None)

        def still() -> bool:
            if self.room.loud:
                silent_since.block = None
            elif silent_since.block is None:
                silent_since.block = self.room.blocks
            return silent_since.block is not None and self.room.blocks - silent_since.block >= 6

        await self.until(still)

    def turns(self) -> list[tuple[str, str]]:
        """`(speaker, text)` of each stored turn."""
        return [(r["speaker"], r["text"]) for r in self.records()]

    def records(self) -> list[dict]:
        """The stored turns, in the order they were written."""
        database = self._config.paths.data_dir / "jarvis.db"
        if not database.exists():
            return []
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            rows = connection.execute(
                "select speaker, channel, text, was_interrupted, off_record, conversation_id, "
                "utterance_id "
                "from turns order by rowid"
            ).fetchall()
            return [dict(row) for row in rows]
        except sqlite3.OperationalError:
            return []
        finally:
            connection.close()
