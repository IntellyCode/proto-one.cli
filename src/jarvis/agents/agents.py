import asyncio
import re
import secrets
import time
from collections.abc import Callable

from loguru import logger

from jarvis.agents.agent import Agent
from jarvis.agents.agent_cores import AgentCores
from jarvis.agents.agent_folders import AgentFolders
from jarvis.agents.agent_history import AgentHistory
from jarvis.agents.agent_notice import agent_notice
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
    AgentQuestion,
    AgentRecord,
    AgentSender,
    AgentStatus,
)
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.session_files import SessionFiles
from jarvis.skills.skills import Skills
from jarvis.tools import Access, Tool


class Agents:
    """Jarvis's agents: the component that starts, holds, persists and reaches them.

    `load()` reads `data/agents/agents.json`; the agents of the stored records that were live come
    back `stopped` and resume from their session ids. `start()` opens an agent on a task. Every
    status change publishes `AgentChanged` and writes the store. A finished query publishes
    `AgentFinished`, and an `escalate` call `AgentAsked`, each with its `Notice`. An agent is
    named by its core (`Core 3` or `3`), its id, the first characters of its id or its name.

    An agent holds a core from its start (`AgentCores`): `max_running` cores in all, so at most
    that many agents run. `message()` and `answer()` wake an agent that is idle, stopped, failed
    or recent, on a core. `tools` are the System 1 tools of `AgentTools`.

    A question stays in its record, open, until `answer()` gives it an answer. A blocking one
    ends the agent's turn, and the answer reaches the agent as a message.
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
        access: Access,
        mac_tools: Callable[[], list[Tool]],
        conversation: Callable[[], str | None],
        assistant: str,
        tool_timeout_s: float,
        clock: Callable[[], float] = time.time,
    ):
        self._config = config
        self._bus = bus
        self._conversation = conversation
        self._clock = clock
        self._store = AgentStore(paths.data_dir / "agents" / "agents.json")
        run_dir = paths.data_dir / "run" / "agents"
        self._folders = AgentFolders(run_dir, paths.wiki_dir)
        self._opener = AgentOpener(
            config,
            gateway,
            AgentPrompt(prompts, skills, standing, run_dir, access.write),
            skills,
            access,
            mac_tools,
            self.ask,
            self._folders,
            paths.data_dir / "run" / "policy",
            tool_timeout_s,
        )
        self._history = AgentHistory(owner, assistant, self._folders)
        self._agents: dict[str, Agent] = {}
        self._announced: dict[str, tuple[AgentStatus, int | None]] = {}
        self._cores = AgentCores(
            lambda: [agent.record for agent in self._agents.values()],
            config.max_running,
            config.keep_s,
            clock,
            self._changed,
        )
        self.tools = AgentTools(self, config).tools

    def load(self) -> None:
        """Reads the stored records; every live agent comes back `stopped`."""
        for record in self._store.load():
            was_live = record.live
            if record.live:
                record.status = "stopped"
                record.ended_ts = record.ended_ts or self._clock()
                self._tell_stopped(record)
            self._agents[record.agent_id] = self._agent(record, loaded=False)
            self._announced[record.agent_id] = (record.status, record.core)
            if was_live:
                self._cores.take(record)
        self._cores.expire()
        self._save()

    async def close(self) -> None:
        """Writes the store and ends every process."""
        self._save()
        await asyncio.gather(*(agent.close() for agent in self._agents.values()))

    def snapshot(self) -> list[AgentRecord]:
        """Returns the records of every agent not deleted, newest first, after the expiry."""
        self._cores.expire()
        return sorted(
            (agent.record for agent in self._agents.values()),
            key=lambda record: record.started_ts,
            reverse=True,
        )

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
        self._cores.take(record)
        agent = self._agent(record, loaded=True)
        self._agents[record.agent_id] = agent
        logger.debug("Agent starts: agent={} model={} effort={}", name, record.model, record.effort)
        await agent.start()
        return record

    async def message(self, agent_id: str, text: str, sender: AgentSender = "owner") -> None:
        """Sends `text` from `sender` to agent `agent_id`; an agent not live wakes with it.

        Raises:
            ValueError: The agent is finished and running agents hold every core.
        """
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
        self._save()

    async def answer(self, agent_id: str, question_id: str, answer: str) -> None:
        """Answers question `question_id` of agent `agent_id` with a message from Jarvis.

        Raises:
            ValueError: The question is unknown or answered, or the message is refused; a refused
                question stays open.
        """
        agent = self._get(agent_id)
        question = next(
            (q for q in agent.record.questions if q.question_id.startswith(question_id)), None
        )
        if question is None or question.answer is not None:
            raise ValueError(f"Agent {agent.record.name} holds no open question {question_id!r}")
        question.answer, question.answered_ts = answer, self._clock()
        try:
            await self._deliver(
                agent, f"Answer to your question {question.question!r}: {answer}", "jarvis"
            )
        except ValueError:
            question.answer = question.answered_ts = None
            raise
        finally:
            self._changed(agent.record)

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
        if blocking:
            agent.block(asked)
        self._changed(agent.record)
        logger.debug(
            "Agent asked: agent={} question_id={} blocking={}",
            agent.record.name,
            asked.question_id,
            blocking,
        )
        self._bus.publish(
            AgentAsked(
                ts=asked.ts,
                agent_id=agent_id,
                name=agent.record.name,
                question=asked.model_copy(),
            )
        )
        news = (
            f"asks ({'blocking' if blocking else 'continues on its default meanwhile'}, "
            f"question id {asked.question_id}, default: {default}): {question}"
        )
        self._bus.publish(agent_notice(agent.record.name, asked.question_id, news, asked.ts))
        if not blocking:
            return f"Noted; continue on your default: {default}"
        return "Asked. End your turn now; the answer reaches you as a message."

    def _tell_stopped(self, record: AgentRecord) -> None:
        news = (
            f"stopped by the restart while working on {record.task[:200]!r}; a message continues it"
        )
        key = f"agent-stopped@{record.agent_id}:{record.ended_ts:.0f}"
        self._bus.publish(agent_notice(record.name, key, news, self._clock()))

    def _agent(self, record: AgentRecord, loaded: bool) -> Agent:
        return Agent(record, self._opener, self._history, self._bus, self._changed, loaded)

    def _get(self, agent_id: str) -> Agent:
        if agent_id not in self._agents:
            raise ValueError(f"No agent {agent_id!r}")
        return self._agents[agent_id]

    async def _deliver(self, agent: Agent, text: str, sender: AgentSender) -> None:
        if not agent.record.live:
            self._cores.take(agent.record)
        await agent.message(text, sender)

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
        if self._announced.get(record.agent_id) != (record.status, record.core):
            self._announced[record.agent_id] = (record.status, record.core)
            self._bus.publish(
                AgentChanged(
                    ts=self._clock(),
                    agent_id=record.agent_id,
                    core=record.core,
                    status=record.status,
                    running_count=self._running(),
                )
            )

    def _save(self) -> None:
        self._store.save([agent.record for agent in self._agents.values()])
