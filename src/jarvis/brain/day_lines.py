from collections.abc import Awaitable, Callable

from jarvis.contracts import Intention, Memory, SignalLine, SignalTag
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.task_store import TaskStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense


class DayLines:
    """The lines of a conversation's first turn: `[Last time]`, `[Today]` and `[Briefing ready]`.

    `[Last time]` says when the previous conversation ended and, once its episode is written,
    what it was about and its topics; one line per open thread (open intentions, night questions
    and held task results); and the pages read since it ended. `[Today]` says how long the owner
    has talked with Jarvis since local midnight, over how many conversations, and their topics
    from the episodes. `[Briefing ready]` comes from `briefing(now)`.
    """

    def __init__(
        self,
        conversations: ConversationStore,
        memories: MemoryRepository,
        tasks: TaskStore,
        time: TimeSense,
        owner: OwnerName,
        intentions: Callable[[], Awaitable[list[Intention]]],
        briefing: Callable[[float], Awaitable[str | None]],
    ) -> None:
        self._conversations = conversations
        self._memories = memories
        self._tasks = tasks
        self._time = time
        self._owner = owner
        self._intentions = intentions
        self._briefing = briefing

    async def lines(self, conversation_id: str, now: float) -> list[SignalLine]:
        """Returns the first-turn lines of a conversation at `now`."""
        lines = await self._last_time(now)
        today = await self._today(conversation_id, now)
        if today is not None:
            lines.append(today)
        text = await self._briefing(now)
        if text is not None:
            lines.append(_line("Briefing ready", text))
        return lines

    async def _last_time(self, now: float) -> list[SignalLine]:
        """Returns the `[Last time]` lines, or none before a conversation has ended."""
        previous = await self._conversations.previous()
        if previous is None:
            return []
        text = f"the last conversation ended {self._time.moment(previous.ended_ts, now)}"
        episode = await self._memories.episode_of(previous.conversation_id)
        if episode is not None:
            text += f"; it was about: {episode.text}"
            topics = episode.attrs.get("topics") or []
            if topics:
                text += f"; topics: {', '.join(topics)}"
        lines = [_line("Last time", text)]
        lines += [
            _line("Last time", f"open: {intention.text} ({_when(intention, self._time)})")
            for intention in await self._intentions()
        ]
        lines += [
            _line(
                "Last time",
                f"open: task {task.task_id} finished and waits for you to tell it: {task.question}",
            )
            for task in await self._tasks.held()
        ]
        gists = await self._memories.created_since(["gist"], previous.ended_ts)
        if gists:
            pages = "; ".join(_page(gist) for gist in gists)
            lines.append(_line("Last time", f"read since then: {len(gists)} pages: {pages}"))
        return lines

    async def _today(self, conversation_id: str, now: float) -> SignalLine | None:
        """Returns the `[Today]` line of the earlier conversations of the day, or None."""
        midnight = self._time.local(now).replace(hour=0, minute=0, second=0, microsecond=0)
        conversations = [
            record
            for record in await self._conversations.since(midnight.timestamp())
            if record.conversation_id != conversation_id
        ]
        if not conversations:
            return None
        minutes = round(
            sum((record.ended_ts or now) - record.started_ts for record in conversations) / 60
        )
        text = (
            f"{self._owner.label} has talked with you {minutes} minutes today over "
            f"{len(conversations)} conversations"
        )
        topics: list[str] = []
        for record in conversations:
            episode = await self._memories.episode_of(record.conversation_id)
            if episode is None:
                continue
            for topic in episode.attrs.get("topics") or []:
                if topic not in topics:
                    topics.append(topic)
        if topics:
            text += f"; topics: {', '.join(topics)}"
        return _line("Today", text)


def _when(intention: Intention, time: TimeSense) -> str:
    """Returns the words that say when an open intention comes due."""
    match intention.trigger:
        case "clock":
            return f"at {time.local(intention.due_ts):%H:%M on %a}"
        case "cue":
            return f"when {intention.cue}"
        case "night":
            return "tonight"
        case "curiosity":
            return "while I read on my own"
        case _:
            return f"at {time.local(intention.due_ts):%H:%M on %a} or when {intention.cue}"


def _page(gist: Memory) -> str:
    """Returns the title of a gist page, or its path when it has no title."""
    return gist.attrs.get("title") or gist.attrs["page"]


def _line(tag: SignalTag, text: str) -> SignalLine:
    return SignalLine(tag=tag, label=None, text=text)
