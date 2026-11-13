import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger
from pydantic import BaseModel

from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import PredictionDraft, SignalLine, WikiPage
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.wiki_read import WikiRead
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.wiki import WikiReader

TOOLS = ["Read", "Glob", "Grep"]
SENTINEL = "QUIET"
QUIET = HeartbeatOutcome(
    outcome="quiet",
    summary="",
    question=None,
    worth_saying=False,
    importance=0,
    instruction=None,
    gist=None,
    grade=None,
    appraisal=None,
)


class WikiReadTick:
    """Reads one wiki page in a fresh Sonnet session over the wiki.

    The session runs at effort low on `heartbeat_wiki.md` with the wiki root as `cwd`, `Read`,
    `Glob` and `Grep` over it, the credential deny rules of `WorkerPolicy`, and the USD cap of
    `HeartbeatConfig`. Two
    queries make the tick. The first gives the page's title, stable
    topic and front matter, read by `WikiReader`, with Jarvis's concern list, and returns a
    `PredictionDraft` of what the page will say under that topic. The second asks Claude to read
    the page and returns a `HeartbeatOutcome`; a reply of the bare sentinel `QUIET` is the quiet
    outcome `QUIET`.

    Each reply is the query's final text, falling back to all its assistant text, and a JSON
    object inside prose or a code fence parses. Every failure is logged with the query's stop
    reason, and the unparsed reply at DEBUG, and ends the tick as a failed read.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: HeartbeatConfig,
        reader: WikiReader,
        prompts: PromptLibrary,
        concerns: Callable[[], Awaitable[str]],
        wiki_dir: Path,
        topics: WikiTopics,
        policy: WorkerPolicy,
    ) -> None:
        self._gateway = gateway
        self._config = config
        self._reader = reader
        self._prompts = prompts
        self._concerns = concerns
        self._wiki_dir = wiki_dir
        self._topics = topics
        self._policy = policy
        self._settings = policy.write("read", writes=False)

    async def run(self, page: Path, tick_id: str) -> tuple[WikiRead | None, float | None]:
        """Predicts, then reads `page`.

        Args:
            page: The page, relative to the wiki root.
            tick_id: The tick, which the session's runs are metered under.

        Returns:
            The read, or None for a failed read, and the session's USD cost so far: the
            cumulative `total_cost_usd` of its latest query, or None before any query returned.
        """
        cost = None
        try:
            wiki_page = await asyncio.to_thread(self._reader.read, page.as_posix())
            topic = await self._topics.topic_for(page.as_posix()) or wiki_page.title
            concerns = await self._concerns()
            session = await self._gateway.open(
                "heartbeat",
                "low",
                tick_id,
                system_prompt=self._prompts.file("heartbeat_wiki"),
                cwd=self._wiki_dir,
                tools=TOOLS,
                read_roots=[self._wiki_dir],
                deny=self._policy.deny(),
                settings=self._settings,
                loop_guard=True,
                max_budget_usd=self._config.max_budget_usd,
            )
            try:
                text, result = await session.text(_predict_prompt(wiki_page, concerns, topic))
                cost = _cost(result, cost)
                prediction = _parsed(text, result, PredictionDraft, tick_id, "prediction")
                if prediction is None:
                    return None, cost
                prediction = prediction.model_copy(update={"topic": topic})
                text, result = await session.text(_read_prompt(wiki_page, tick_id))
                cost = _cost(result, cost)
                if _reply(text, result).strip().strip("`").strip().rstrip(".") == SENTINEL:
                    outcome = QUIET
                else:
                    outcome = _parsed(text, result, HeartbeatOutcome, tick_id, "read")
            finally:
                await session.close()
        except Exception:
            logger.exception("Wiki read tick {} on {} failed", tick_id, page)
            return None, cost
        if outcome is None:
            return None, cost
        return WikiRead(page=wiki_page, prediction=prediction, outcome=outcome), cost


def _reply(text: str, result: RunResult) -> str:
    return result.result or text


def _cost(result: RunResult, cost: float | None) -> float | None:
    return cost if result.cost_usd is None else result.cost_usd


def _parsed[T: BaseModel](
    text: str, result: RunResult, model: type[T], tick_id: str, step: str
) -> T | None:
    reply = _reply(text, result)
    try:
        return JsonReply.parse(reply, model)
    except ValueError as error:
        logger.warning(
            "Wiki read tick {} {} reply failed to parse (stop {}, error {}, turns {}): {}",
            tick_id,
            step,
            result.stop_reason,
            result.is_error,
            result.num_turns,
            type(error).__name__,
        )
        logger.debug("Wiki read tick {} {} unparsed reply: {!r}", tick_id, step, reply)
        return None


def _predict_prompt(page: WikiPage, concerns: str, topic: str) -> str:
    return SignalRenderer().render(
        [
            SignalLine(
                tag="Context",
                label=None,
                text="Step 1, before reading. Reply with the prediction JSON object alone.\n"
                f"Page: {page.path}\nTitle: {page.title}\nCategory: {topic}\n"
                f"Authors: {'; '.join(page.authors) or 'none'}\n"
                f"Year: {page.year or 'none'}\nTags: {', '.join(page.tags) or 'none'}",
            ),
            SignalLine(tag="Context", label=None, text=f"My concerns:\n{concerns}"),
        ]
    )


def _read_prompt(page: WikiPage, tick_id: str) -> str:
    return SignalRenderer().render(
        [
            SignalLine(
                tag="Context",
                label=None,
                text=f"Step 2. Read {page.path} now, then reply with the read JSON object alone. "
                f"The id of this read is {tick_id}; the grade's prediction_id carries it.",
            )
        ]
    )
