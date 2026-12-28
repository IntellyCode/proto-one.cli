import asyncio
import re
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool
from loguru import logger

from jarvis.agents.agent import Agent
from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_history import AgentHistory
from jarvis.agents.agent_opener import AgentOpener
from jarvis.agents.agent_prompt import AgentPrompt
from jarvis.agents.agent_store import AgentStore
from jarvis.agents.agent_tools import AgentTools
from jarvis.bus.event_bus import EventBus
from jarvis.config.agents_config import AgentsConfig
from jarvis.config.paths_config import PathsConfig
from jarvis.contracts import (
    AgentAsked,
    AgentChanged,
    AgentEntry,
    AgentFinished,
    AgentQuestion,
    AgentRecord,
    AgentSender,
    AgentStatus,
    AgentStopped,
)
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.session_files import SessionFiles
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.skills.skills import Skills

STOPPED = "The task was stopped"


ANSWER_SHARE = 0.9


class Agents:
    """Jarvis's agents: the component that starts, holds, persists and reaches them.

    `load()` reads `data/agents/agents.json`; the agents of the stored records that were live come
    back `stopped` and resume from their session ids. `snapshot()` lists the records of every
    agent not deleted, newest first. `start()` opens an agent on a task, refused
    while `max_running` agents start or run. Every status change publishes `AgentChanged` and
    writes the store. A finished query publishes `AgentFinished` and an `escalate` call
    `AgentAsked`. A blocking question holds a future that `answer()` resolves; `stop()` and
    `delete()` resolve it with "The task was stopped". A blocking question waits nine tenths of
    `tool_timeout_s`, inside the CLI's own tool limit, then its reply says Denis has yet to
    answer. An answer to a question nobody waits on reaches the agent as a message. `message()`
    sends to a live agent and wakes an idle, stopped,
    failed or recent agent with the message, on the lowest free core; while every core runs an
    agent the message is kept, `record.waiting` is set, and the agent wakes when a core frees.
    `entries()` returns an
    agent's conversation, rebuilt from its session transcript while the agent has none in memory.
    `unsettled()` returns the events of the stored reports, the open questions and the agents
    `load()` stopped mid-work, which the app publishes at start so System 1 receives what a
    restart interrupted; a reload stops every working agent and a message continues it. `tools`
    are the System 1 tools of `AgentTools`. An agent is named by its core (`Core 3` or `3`), its
    id, the first 8 characters of its id or its name. An agent holds the lowest free core from its
    start; it keeps the core while it runs and for `keep_s` seconds after it finishes, when it
    becomes recent and the core is free (`snapshot` and every start and wake apply the expiry).
    With every core held, a start moves the finished agent idle longest to recent and takes its
    core; a recent agent takes the lowest free core when `message` or `answer` reopens
    it, `load()` gives a core to each agent it stops mid-work. `close()` writes the store
    and ends every process.
    """

    def __init__(
        self,
        config: AgentsConfig,
        paths: PathsConfig,
        gateway: ClaudeGateway,
        bus: EventBus,
        owner: OwnerName,
        prompts: PromptLibrary,
        skills: Skills,
        standing: StandingSections,
        policy: WorkerPolicy,
        mac_tools: Callable[[], list[SdkMcpTool[Any]]],
        conversation: Callable[[], str | None],
        assistant: str,
        write_roots: list[Path],
        tool_timeout_s: float,
        clock: Callable[[], float] = time.time,
    ):
        self._config = config
        self._bus = bus
        self._conversation = conversation
        self._clock = clock
        self._tool_timeout_s = tool_timeout_s
        self._store = AgentStore(paths.data_dir / "agents" / "agents.json")
        run_dir = paths.data_dir / "run" / "agents"
        self._folders = AgentFolders(run_dir, paths.wiki_dir)
        self._opener = AgentOpener(
            config,
            gateway,
            AgentPrompt(prompts, skills, standing, run_dir, write_roots),
            skills,
            policy,
            mac_tools,
            self.ask,
            self._folders,
            [paths.wiki_dir, paths.workspace_dir],
            write_roots,
        )
        self._history = AgentHistory(owner, assistant, self._folders)
        self._agents: dict[str, Agent] = {}
        self._announced: dict[str, tuple[AgentStatus, int | None, bool]] = {}
        self._held: dict[str, list[tuple[str, AgentSender]]] = {}
        self._draining = False
        self._wakes: set[asyncio.Task[None]] = set()
        self._interrupted: list[AgentStopped] = []
        self._waiting: dict[tuple[str, str], asyncio.Future[str]] = {}
        self.tools = AgentTools(self, config).tools

    def load(self) -> None:
        """Reads the stored records; every live agent comes back `stopped`."""
        for record in self._store.load():
            was_live = record.live
            record.waiting = False
            if record.live:
                record.status = "stopped"
                record.ended_ts = record.ended_ts or self._clock()
                self._interrupted.append(
                    AgentStopped(
                        ts=self._clock(),
                        agent_id=record.agent_id,
                        name=record.name,
                        task=record.task,
                        stopped_ts=record.ended_ts,
                    )
                )
            self._agents[record.agent_id] = self._agent(record, loaded=False)
            self._announced[record.agent_id] = (record.status, record.core, False)
            if was_live and record.core is None:
                self._take_core(record)
        self._expire()
        self._save()

    async def close(self) -> None:
        """Writes the store, resolves every waiting question and ends every process."""
        self._save()
        for future in self._waiting.values():
            if not future.done():
                future.set_result(STOPPED)
        await asyncio.gather(*(agent.close() for agent in self._agents.values()))

    def snapshot(self) -> list[AgentRecord]:
        """Returns the records of every agent not deleted, newest first, after the expiry."""
        self._expire()
        return sorted(
            (agent.record for agent in self._agents.values()),
            key=lambda record: record.started_ts,
            reverse=True,
        )

    def unsettled(self, since: float) -> list[AgentFinished | AgentAsked | AgentStopped]:
        """Returns the report and every open question of the agents active since `since`.

        The stop of each agent `load()` stopped mid-work comes with them. The events are the ones
        the agents published when the report and the questions arose; the proposal queue's delivery
        ledger tells which of them System 1 already received.
        """
        events: list[AgentFinished | AgentAsked | AgentStopped] = list(self._interrupted)
        for agent in self._agents.values():
            record = agent.record
            if (record.ended_ts or record.started_ts) < since:
                continue
            if record.report:
                events.append(
                    AgentFinished(
                        ts=self._clock(),
                        agent_id=record.agent_id,
                        name=record.name,
                        report=record.report,
                    )
                )
            events += [
                AgentAsked(ts=self._clock(), agent_id=record.agent_id, name=record.name, question=q)
                for q in record.questions
                if q.answer is None
            ]
        return events

    def now(self) -> float:
        """Returns the agents' clock time."""
        return self._clock()

    def record(self, agent_id: str) -> AgentRecord:
        """Returns the record of agent `agent_id`."""
        return self._get(agent_id).record

    async def entries(self, agent_id: str) -> list[AgentEntry]:
        """Returns the conversation of agent `agent_id`, in order."""
        agent = self._get(agent_id)
        await agent.load_entries()
        return list(agent.entries)

    def resolve(self, ref: str) -> str:
        """Returns the id of the agent `ref` names.

        `ref` is an id, an id prefix of 4 or more characters, a name, a heading or a core.

        Raises:
            ValueError: No agent or several agents match.
        """
        ref = ref.strip()
        matches = (
            [
                agent.record.agent_id
                for agent in self._agents.values()
                if ref.lower() in (agent.record.agent_id, agent.record.name.lower())
            ]
            or [
                agent.record.agent_id
                for agent in self._agents.values()
                if agent.record.heading.lower() == ref.lower()
            ]
            or [
                agent.record.agent_id
                for agent in self._agents.values()
                if (core := re.fullmatch(r"(?:core\s*)?(\d+)", ref, re.IGNORECASE))
                and agent.record.core == int(core.group(1))
            ]
            or [
                agent.record.agent_id
                for agent in self._agents.values()
                if len(ref) >= 4 and agent.record.agent_id.startswith(ref.lower())
            ]
        )
        if len(matches) != 1:
            raise ValueError(f"{ref!r} names {len(matches)} agents")
        return matches[0]

    async def start(self, task: str, name: str | None = None, title: str = "") -> AgentRecord:
        """Starts an agent on `task` on the configured model and effort and returns its record.

        `title` is the few words that say what the agent is for.

        Raises:
            ValueError: `max_running` agents already run or the name is taken.
        """
        running = self._running()
        if running >= self._config.max_running:
            raise ValueError(
                f"{running} of {self._config.max_running} agents run; wait or stop one"
            )
        name = self._name(task, name)
        record = AgentRecord(
            agent_id=secrets.token_hex(16),
            name=name,
            title=title.strip(),
            task=task,
            model=self._config.model,
            effort=self._config.effort,
            status="starting",
            started_ts=self._clock(),
            conversation_id=self._conversation(),
        )
        self._expire()
        self._take_core(record)
        agent = self._agent(record, loaded=True)
        self._agents[record.agent_id] = agent
        logger.debug("Agent starts: agent={} model={} effort={}", name, record.model, record.effort)
        await agent.start()
        return record

    async def message(self, agent_id: str, text: str, sender: AgentSender = "owner") -> None:
        """Sends `text` from `sender` to agent `agent_id`; an agent not live wakes with it."""
        await self._deliver(self._get(agent_id), text, sender)

    async def interrupt(self, agent_id: str) -> None:
        """Cuts the query agent `agent_id` runs; the agent stays alive."""
        await self._get(agent_id).interrupt()

    async def stop(self, agent_id: str) -> None:
        """Interrupts and closes agent `agent_id`."""
        await self._get(agent_id).stop()

    async def delete(self, agent_id: str) -> None:
        """Stops agent `agent_id`, drops its record and entries and deletes its transcript."""
        agent = self._get(agent_id)
        await agent.stop()
        session_id = agent.record.session_id
        if session_id is not None:
            SessionFiles(self._folders.of(session_id)).delete(session_id)
        del self._agents[agent_id]
        del self._announced[agent_id]
        self._held.pop(agent_id, None)
        agent.record.waiting = False
        self._save()
        self._drain()

    async def answer(self, agent_id: str, question_id: str, answer: str) -> None:
        """Answers question `question_id` of agent `agent_id`.

        A waiting agent receives the answer as its `escalate` result; any other agent receives
        it as a message from Jarvis, and a stopped agent resumes with it.

        Raises:
            ValueError: The question is unknown or answered.
        """
        agent = self._get(agent_id)
        question = next(
            (q for q in agent.record.questions if q.question_id.startswith(question_id)), None
        )
        if question is None or question.answer is not None:
            raise ValueError(f"Agent {agent.record.name} holds no open question {question_id!r}")
        question.answer = answer
        question.answered_ts = self._clock()
        self._changed(agent.record)
        waiter = self._waiting.get((agent_id, question.question_id))
        if waiter is not None and not waiter.done():
            waiter.set_result(f"Answer: {answer}")
        else:
            await self._deliver(
                agent, f"Answer to your question {question.question!r}: {answer}", "jarvis"
            )

    async def ask(self, agent_id: str, question: str, blocking: bool, default: str) -> str:
        """Records an agent's `escalate` call, publishes it and returns the tool reply."""
        agent = self._get(agent_id)
        asked = AgentQuestion(
            question_id=secrets.token_hex(3),
            ts=self._clock(),
            question=question,
            blocking=blocking,
            default=default,
        )
        agent.record.questions.append(asked)
        self._changed(agent.record)
        logger.debug(
            "Agent asked: agent={} question_id={} blocking={}",
            agent.record.name,
            asked.question_id,
            blocking,
        )
        key = (agent_id, asked.question_id)
        future = asyncio.get_running_loop().create_future() if blocking else None
        if future is not None:
            self._waiting[key] = future
        self._bus.publish(
            AgentAsked(
                ts=self._clock(),
                agent_id=agent_id,
                name=agent.record.name,
                question=asked.model_copy(),
            )
        )
        if future is None:
            return f"Noted; continue on your default: {default}"
        try:
            return await asyncio.wait_for(future, self._tool_timeout_s * ANSWER_SHARE)
        except TimeoutError:
            return "Denis has yet to answer; his answer reaches you as a message."
        finally:
            self._waiting.pop(key, None)

    def _agent(self, record: AgentRecord, loaded: bool) -> Agent:
        return Agent(record, self._opener, self._history, self._bus, self._changed, loaded)

    def _get(self, agent_id: str) -> Agent:
        if agent_id not in self._agents:
            raise ValueError(f"No agent {agent_id!r}")
        return self._agents[agent_id]

    async def _deliver(self, agent: Agent, text: str, sender: AgentSender) -> None:
        record = agent.record
        if record.live:
            await agent.message(text, sender)
            return
        if record.agent_id in self._held:
            self._held[record.agent_id].append((text, sender))
            return
        try:
            self._activate(record)
        except ValueError:
            self._held[record.agent_id] = [(text, sender)]
            record.waiting = True
            logger.debug(
                "Agent waits for a core: agent={} running={} max_running={}",
                record.name,
                self._running(),
                self._config.max_running,
            )
            self._changed(record)
            return
        await agent.resume(text, sender)

    def _drain(self) -> None:
        """Wakes the agents whose messages wait, in arrival order, while a core is free."""
        if self._draining:
            return
        self._draining = True
        try:
            for agent_id in list(self._held):
                agent = self._agents[agent_id]
                try:
                    self._activate(agent.record)
                except ValueError:
                    return
                messages = self._held.pop(agent_id)
                agent.record.waiting = False
                self._changed(agent.record)
                wake = asyncio.create_task(self._wake(agent, messages))
                self._wakes.add(wake)
                wake.add_done_callback(self._wakes.discard)
        finally:
            self._draining = False

    async def _wake(self, agent: Agent, messages: list[tuple[str, AgentSender]]) -> None:
        try:
            for text, sender in messages:
                await agent.resume(text, sender)
        except Exception:
            logger.exception("Agent {} failed to wake", agent.record.name)

    def _activate(self, record: AgentRecord) -> None:
        self._expire()
        if record.core is None:
            self._take_core(record)

    def _take_core(self, record: AgentRecord) -> None:
        """Gives `record` the lowest free core.

        With every core held, the finished agent idle longest moves to recent and `record` takes
        its core.

        Raises:
            ValueError: Every core belongs to a running agent.
        """
        held = {a.record.core for a in self._agents.values() if a.record.core is not None}
        free = next((n for n in range(1, self._config.max_running + 1) if n not in held), None)
        if free is None:
            finished = [
                a.record for a in self._agents.values() if a.record.core and not a.record.live
            ]
            if not finished:
                limit = self._config.max_running
                raise ValueError(f"{limit} of {limit} agents run; wait or stop one")
            oldest = min(finished, key=lambda r: r.ended_ts or 0.0)
            free, oldest.core = oldest.core, None
            self._changed(oldest)
        record.core = free

    def _expire(self) -> None:
        """Moves every agent finished `keep_s` seconds ago to recent, freeing its core."""
        now = self._clock()
        for agent in list(self._agents.values()):
            record = agent.record
            if (
                record.core is not None
                and not record.live
                and record.ended_ts is not None
                and now - record.ended_ts >= self._config.keep_s
            ):
                record.core = None
                self._changed(record)

    def _running(self) -> int:
        return sum(
            agent.record.status in ("starting", "running") for agent in self._agents.values()
        )

    def _name(self, task: str, name: str | None) -> str:
        base = (name or "").strip() or re.sub(r"[^a-z0-9]+", "-", task.lower())[:24].strip("-")
        taken = {agent.record.name.lower() for agent in self._agents.values()}
        if name and base.lower() in taken:
            raise ValueError(f"An agent is already named {base!r}")
        unique, index = base or "agent", 1
        while unique.lower() in taken:
            index += 1
            unique = f"{base}-{index}"
        return unique

    def _changed(self, record: AgentRecord) -> None:
        self._save()
        waiting = record.waiting
        if self._announced.get(record.agent_id) != (record.status, record.core, waiting):
            self._announced[record.agent_id] = (record.status, record.core, waiting)
            self._bus.publish(
                AgentChanged(
                    ts=self._clock(),
                    agent_id=record.agent_id,
                    core=record.core,
                    status=record.status,
                    running_count=self._running(),
                )
            )
        if not record.live:
            for (agent_id, _), future in self._waiting.items():
                if agent_id == record.agent_id and not future.done():
                    future.set_result(STOPPED)
            self._drain()

    def _save(self) -> None:
        self._store.save([agent.record for agent in self._agents.values()])
