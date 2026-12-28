import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.brain.anchor import Anchor
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.responder_session import ResponderSession
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.turn_context import TurnContext
from jarvis.bus import EventBus
from jarvis.config.responder_config import ResponderConfig
from jarvis.contracts import HandoverState, SessionHandedOver
from jarvis.ids import new_id
from jarvis.sdk.rolling_handover import RollingHandover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.session_files import SessionFiles

PRIME = (
    "[Status]: Your system opened this session to continue the conversation above. Reply with the "
    "single word: ready."
)
WARM = "[Status]: Your system is starting this session. Reply with the single word: ready."
EMPTY = TurnContext(text="")


class Conversation:
    """System 1's session and the lines it keeps of the conversation, across sessions.

    A query holds `lock`, takes `connected()` and calls `begin()` as it is sent, which marks the
    point before it. Then either `join()` adds the lines of its reply and the query stands, or
    `withdraw()` rewinds the session to that point. `keep()` rewinds a stopped reply to the
    latest step that happened. The session rolls over at `handover_at` and `force_at` tokens with
    a summary and the latest lines, and lines the old session alone held open the next message.
    One transcript stays on disk.

    Args:
        context: Writes each session's system prompt.
        config: The thresholds of the handover.
        cwd: The folder of the sessions and their transcripts.
        ledger: The speech lines of the live session.
        bus: Receives `SessionHandedOver`.
        new_session: Returns an unopened session for a job id.
        summarise: Folds the older lines into the summary at a handover.
    """

    def __init__(
        self,
        context: ContextAssembler,
        config: ResponderConfig,
        cwd: Path,
        ledger: SpeechLedger,
        bus: EventBus,
        new_session: Callable[[str, SessionFiles], ResponderSession],
        summarise: Callable[[str | None, list[str], str], Awaitable[str | None]],
    ):
        self.prompt: SessionPrompt | None = None
        self._context = context
        self._config = config
        self._cwd = cwd
        self._ledger = ledger
        self._bus = bus
        self._new_session = new_session
        self._files = SessionFiles(cwd)
        self.lock = asyncio.Lock()
        self._opening = asyncio.Lock()
        self._anchor = Anchor()
        self._expected = False
        self._closing = False
        self._ended: list[ResponderSession] = []
        self._kept: list[ResponderSession] = []
        self._catch_up: list[str] = []
        self._resume_point: tuple[str, str] | None = None
        self._resume_seed: tuple[str | None, list[str]] = (None, [])
        self._closed_point: tuple[str, str] | None = None
        self._inherited: str | None = None
        self._handover: RollingHandover[ResponderSession, SessionPrompt] = RollingHandover(
            handover_at=config.handover_at,
            force_at=config.force_at,
            carry_verbatim=config.carry_verbatim,
            summarise=summarise,
            open_session=self._connect,
            close=self._end,
            prime=self._prime,
            install=self._install,
            lock=self.lock,
            label="Responder",
        )

    @property
    def session(self) -> ResponderSession | None:
        """Returns the live session, or None."""
        return self._handover.session

    @property
    def job_id(self) -> str:
        """Returns the job id of the live session, or an empty string."""
        return self._handover.job_id or ""

    @property
    def last_result(self) -> RunResult | None:
        """Returns the `RunResult` of the latest completed query of the live session."""
        return None if self.session is None else self.session.result

    async def start(self):
        """Opens the session, resuming a restored transcript point, and deletes other transcripts.

        Raises:
            UsagePausedError: While Claude usage is spent.
        """
        self._cwd.mkdir(parents=True, exist_ok=True)
        resume = self._resume_point
        self._files.clear(keep=None if resume is None else resume[0])
        self._inherited = None if resume is None else resume[0]
        await self._open()
        if self._config.warm_at_start and resume is None:
            await self._warm()

    async def connected(self) -> ResponderSession:
        """Returns the live session, opening one when there is none."""
        if self.session is None:
            await self._open()
        session = self.session
        if session is None:
            raise ConnectionTroubleError("Responder session is closed")
        return session

    def expect(self, more: bool):
        """With `more`, opens the fork at the anchor ahead of the next query's rewind."""
        self._expected = more
        self._prepare()

    def begin(self, session: ResponderSession) -> list[str]:
        """Marks a query about to go to `session`; returns the catch-up lines it is to carry."""
        if session.owns_point and not self._anchor.waiting:
            self._clear_kept()
        self._anchor.hold(session)
        self._prepare()
        caught_up, self._catch_up = self._catch_up, []
        return caught_up

    def join(self, lines: list[str], session: ResponderSession | None):
        """Adds the `lines` of a reply that is over, whose query went to `session`, or None.

        The query stands. A session handed over since then gets the lines with its next message,
        and the live session's context size starts the next handover.
        """
        self._handover.lines.extend(lines)
        if session is None:
            return
        self._anchor.lose("the reply stands")
        if self.job_id and self.job_id != session.job_id:
            self._catch_up.extend(lines)
        elif session is self.session and session.result is not None:
            self._handover.watch(session.result.context_tokens)

    def add(self, line: str):
        """Adds one line that no query carries."""
        self._handover.lines.append(line)

    def put_back(self, session: ResponderSession | None, caught_up: list[str]):
        """Returns the catch-up lines of a query sent to `session` that nothing came of."""
        if session is not None and self.job_id in ("", session.job_id):
            self._catch_up[:0] = caught_up

    async def withdraw(
        self,
        session: ResponderSession | None,
        caught_up: list[str],
        gone: list[str],
        unsaid: list[str],
    ):
        """Takes a query sent to `session` out of it, with its speech lines `gone`.

        `caught_up` open the next message again and the turns `unsaid` get their `[Said aloud]`
        lines again. A query that was never sent, with `session` None, leaves nothing to take.
        """
        self.put_back(session, caught_up)
        live = self.session
        if session is None or live is None or not self._anchor.holds(live):
            return
        await self._rewind(live, self._anchor.point, gone, unsaid)

    async def keep(self, session: ResponderSession, played: set[str], lines: dict[str, str]):
        """Rewinds `session` to the latest step of its stopped query that happened.

        `played` are the speech ids heard whole and `lines` the speech id of each `speak` call of
        the query by its tool-use id.
        """
        if session is not self.session:
            return
        point = session.kept_point(played)
        kept = set() if point is None else session.kept_calls(point)
        gone = [line for call, line in lines.items() if call not in kept]
        await self._rewind(session, point, gone, [])

    async def drop(self, session: ResponderSession):
        """Discards a failed `session`; the next query opens one from the lines."""
        if self.session is session:
            self._handover.detach()
            self._anchor.lose("the session is gone")
        try:
            await session.discard()
        except Exception:
            logger.exception("Closing a dropped responder session failed")
        self._clear_kept()

    def snapshot(self) -> HandoverState:
        """Returns the summary, the lines, the catch-up lines, the transcript point and its seed."""
        session, prompt = self.session, self.prompt
        return HandoverState(
            summary=self._handover.summary,
            lines=list(self._handover.lines),
            pending=list(self._catch_up),
            point=self._closed_point if session is None else self._standing_point(session),
            seed_summary=None if prompt is None else prompt.summary,
            seed_lines=[] if prompt is None else list(prompt.carried),
        )

    def restore(self, state: HandoverState):
        """Sets the history from `state`, before `start`."""
        self._handover.restore(state.summary, state.lines)
        self._catch_up = list(state.pending)
        self._resume_point = state.point
        self._resume_seed = (state.seed_summary, list(state.seed_lines))

    def carry(self, lines: list[str]):
        """Adds `lines` the session lacks, ahead of a close: the next message opens with them."""
        self._handover.lines.extend(lines)
        self._catch_up.extend(lines)

    async def close(self):
        """Stops handing over and closes the session; `snapshot()` keeps its point.

        The transcript of the live session stays until `delete_transcripts()`.
        """
        self._closing = True
        session = self.session
        self._closed_point = None if session is None else self._standing_point(session)
        await self._anchor.close()
        await self._handover.close()

    def delete_transcripts(self):
        """Deletes the transcripts of the sessions `close()` ended."""
        ended, self._ended = self._ended, []
        for session in ended:
            session.delete_transcript()
        self._clear_kept()

    def _standing_point(self, session: ResponderSession) -> tuple[str, str] | None:
        """Returns the point of `session` up to which all it carries stands."""
        return self._anchor.point if self._anchor.holds(session) else session.point

    def _prepare(self):
        if self._expected and self.session is not None:
            self._anchor.prepare(self.session)

    async def _rewind(
        self,
        session: ResponderSession,
        point: tuple[str, str] | None,
        gone: list[str],
        unsaid: list[str],
    ):
        """Takes everything after `point` out of System 1's session.

        The conversation continues on a fork of `session` at `point`, or on a fresh session with
        no point or no fork. The speech lines `gone` leave the ledger.
        """
        started_ts = time.monotonic()
        fork = None if point is None else await self._anchor.take(session, point)
        async with self.lock:
            self._ledger.drop(gone)
            if self.session is not session:
                if fork is not None:
                    self._anchor.retire(fork)
                return
            self._anchor.lose("the session is rewound")
            if self.prompt is not None:
                self.prompt.said.difference_update(unsaid)
            if fork is not None:
                self._handover.attach(fork, self.job_id)
        logger.debug(
            "Session rewound: anchor={} fork={} took_s={:.2f}",
            None if point is None else point[1],
            None if fork is None else fork.session_id,
            time.monotonic() - started_ts,
        )
        if fork is not None:
            self._kept.append(session)
            self._anchor.retire(session, keep_transcript=True)
            return
        await self.drop(session)
        try:
            await self._open()
        except Exception as error:
            logger.warning("Responder session stays closed after a rewind: {}", error)

    def _clear_kept(self):
        if self._inherited is not None:
            self._files.delete(self._inherited)
            self._inherited = None
        kept, self._kept = self._kept, []
        for session in kept:
            session.delete_transcript()

    async def _open(self):
        async with self._opening:
            if self.session is not None:
                return
            resumed = self._resume_point is not None
            carried = self._handover.carried()
            session, job_id, prompt = await self._connect(self._handover.summary, carried)
            self._handover.attach(session, job_id)
            self.prompt = prompt
            self._ledger.reset()
            if not resumed:
                self._catch_up = [line for line in self._catch_up if line not in carried]

    async def _connect(
        self, summary: str | None, carried: list[str]
    ) -> tuple[ResponderSession, str, SessionPrompt]:
        rewind, self._resume_point = self._resume_point, None
        if rewind is not None:
            summary, carried = self._resume_seed
        job_id = new_id("responder")
        prompt = await self._context.session_prompt(job_id, summary, carried)
        session = self._new_session(job_id, self._files)
        await session.open(prompt, rewind)
        return session, job_id, prompt

    async def _warm(self):
        """Sends one minimal query so the system prompt is cached before the first turn."""
        session = self.session
        if session is None:
            return
        try:
            async for _ in session.stream(WARM, EMPTY):
                pass
        except Exception as error:
            logger.warning("Responder warm-up failed: {}", error)
            return
        result = session.result
        if result is not None:
            logger.debug(
                "Responder warm-up: session={} cost_usd={:.4f}", session.session_id, result.cost_usd
            )

    async def _prime(self, session: ResponderSession):
        async for _ in session.stream(PRIME, EMPTY):
            pass

    async def _install(
        self, session: ResponderSession, prompt: SessionPrompt, caught_up: list[str]
    ):
        self._anchor.lose("the session is handed over")
        self.prompt = prompt
        self._catch_up = caught_up
        self._ledger.reset()
        self._bus.publish(SessionHandedOver(ts=time.time()))

    async def _end(self, session: ResponderSession):
        if self._closing:
            await session.close()
            self._ended.append(session)
        else:
            await session.discard()
