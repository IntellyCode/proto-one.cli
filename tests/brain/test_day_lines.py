from collections.abc import Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from jarvis.brain.day_lines import DayLines
from jarvis.contracts import Intention, SignalLine
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from tests.contracts.samples import WORKER_TASK_RECORD
from tests.fakes.owner import owner
from tests.personality.samples import memory as memory_op

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 11, 6, 19, 12, tzinfo=BERLIN).timestamp()


async def no_intentions() -> list[Intention]:
    """Returns no open intentions."""
    return []


async def no_briefing(now: float) -> str | None:
    """Returns no briefing."""
    return None


def sense(memory: MemoryStore, speaker: OwnerName) -> TimeSense:
    """Returns the time sense of the test store."""
    return TimeSense(
        memory.turns, memory.conversations, memory.heartbeats, "Europe/Berlin", speaker
    )


def day_lines(
    memory: MemoryStore,
    speaker: OwnerName,
    time: TimeSense,
    intentions: Callable[[], Awaitable[list[Intention]]] = no_intentions,
    briefing: Callable[[float], Awaitable[str | None]] = no_briefing,
) -> DayLines:
    """Returns the day lines over the test store."""
    return DayLines(
        memory.conversations, memory.memories, memory.tasks, time, speaker, intentions, briefing
    )


def texts(lines: list[SignalLine], tag: str) -> list[str]:
    """Returns the texts of the lines with `tag`."""
    return [line.text for line in lines if line.tag == tag]


async def ended(memory: MemoryStore, conversation_id: str, ended_ts: float) -> None:
    """Stores a half-hour conversation that ended at `ended_ts`."""
    await memory.conversations.open(conversation_id, ended_ts - 1800)
    await memory.conversations.close(conversation_id, ended_ts, 4)


async def test_last_time_names_the_end_and_the_episode(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await ended(memory, "C-old", NOW - 600)
    await memory.memories.apply(
        [
            memory_op(
                "episode",
                "We compared the two urns.",
                conversation_id="C-old",
                topics=["ambiguity", "urns"],
            )
        ],
        "sleep_agent",
        "S-1",
    )
    lines = await day_lines(memory, speaker, time).lines("C-new", NOW)
    assert texts(lines, "Last time")[0] == (
        f"the last conversation ended {time.moment(NOW - 600, NOW)}; it was about: "
        "We compared the two urns.; topics: ambiguity, urns"
    )


async def test_last_time_waits_for_an_unwritten_episode(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await ended(memory, "C-old", NOW - 600)
    lines = await day_lines(memory, speaker, time).lines("C-new", NOW)
    assert texts(lines, "Last time") == [
        f"the last conversation ended {time.moment(NOW - 600, NOW)}"
    ]


async def test_open_intentions_and_held_tasks_are_threads(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await ended(memory, "C-old", NOW - 600)
    due = datetime(2026, 11, 7, 7, 30, tzinfo=BERLIN).timestamp()

    async def intentions() -> list[Intention]:
        return [
            Intention(
                intention_id="I-1",
                text="Ask about the train.",
                trigger="clock",
                due_ts=due,
                cue=None,
                status="open",
                created_ts=NOW - 300,
            ),
            Intention(
                intention_id="I-2",
                text="Check the report.",
                trigger="cue",
                due_ts=None,
                cue="the report",
                status="open",
                created_ts=NOW - 200,
            ),
            Intention(
                intention_id="I-3",
                text="Think about the theorem.",
                trigger="night",
                due_ts=None,
                cue=None,
                status="open",
                created_ts=NOW - 100,
            ),
        ]

    await memory.tasks.upsert(
        WORKER_TASK_RECORD.model_copy(
            update={
                "task_id": "K-9",
                "question": "Where is the report?",
                "status": "done",
                "finished_ts": NOW - 400,
                "held": True,
            }
        )
    )
    lines = await day_lines(memory, speaker, time, intentions).lines("C-new", NOW)
    local = time.local(due)
    assert texts(lines, "Last time") == [
        f"the last conversation ended {time.moment(NOW - 600, NOW)}",
        f"open: Ask about the train. (at {local:%H:%M on %a})",
        "open: Check the report. (when the report)",
        "open: Think about the theorem. (tonight)",
        "open: task K-9 finished and waits for you to tell it: Where is the report?",
    ]


async def test_an_open_curiosity_intention_reads_while_i_read(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await ended(memory, "C-old", NOW - 600)

    async def intentions() -> list[Intention]:
        return [
            Intention(
                intention_id="I-1",
                kind="curiosity",
                text="quantum error correction",
                trigger="curiosity",
                due_ts=None,
                cue=None,
                status="open",
                created_ts=NOW - 300,
            )
        ]

    lines = await day_lines(memory, speaker, time, intentions).lines("C-new", NOW)
    assert texts(lines, "Last time") == [
        f"the last conversation ended {time.moment(NOW - 600, NOW)}",
        "open: quantum error correction (while I read on my own)",
    ]


async def test_pages_read_since_are_listed(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await ended(memory, "C-old", NOW - 600)
    await memory.memories.apply(
        [
            memory_op("gist", "The urns.", title="Urns", page="AmbiguityWiki/urns.md"),
            memory_op("gist", "The risk.", page="PoliticalRiskWiki/risk.md"),
        ],
        "sleep_agent",
        "S-1",
    )
    lines = await day_lines(memory, speaker, time).lines("C-new", NOW)
    read = next(text for text in texts(lines, "Last time") if text.startswith("read since"))
    assert read.startswith("read since then: 2 pages: ")
    assert "Urns" in read
    assert "PoliticalRiskWiki/risk.md" in read


async def test_today_sums_the_earlier_conversations_of_the_day(memory):
    speaker = owner()
    time = sense(memory, speaker)
    midnight = time.local(NOW).replace(hour=0, minute=0, second=0, microsecond=0)
    morning = midnight.replace(hour=9, minute=0).timestamp()
    noon = midnight.replace(hour=12, minute=0).timestamp()
    yesterday = midnight.timestamp() - 3600
    await memory.conversations.open("C-a", morning)
    await memory.conversations.close("C-a", morning + 1800, 3)
    await memory.conversations.open("C-b", noon)
    await memory.conversations.close("C-b", noon + 1200, 2)
    await memory.conversations.open("C-y", yesterday - 900)
    await memory.conversations.close("C-y", yesterday, 5)
    await memory.memories.apply(
        [
            memory_op(
                "episode", "Risk came up.", conversation_id="C-a", topics=["risk", "urns"]
            ),
            memory_op(
                "episode", "Risk again.", conversation_id="C-b", topics=["urns", "ambition"]
            ),
        ],
        "sleep_agent",
        "S-1",
    )
    lines = await day_lines(memory, speaker, time).lines("C-new", NOW)
    assert texts(lines, "Today") == [
        "Denis has talked with you 50 minutes today over 2 conversations; topics: risk, urns, "
        "ambition"
    ]


async def test_no_previous_conversation_gives_no_last_time(memory):
    speaker = owner()
    time = sense(memory, speaker)
    await memory.conversations.open("C-1", NOW - 60)
    lines = await day_lines(memory, speaker, time).lines("C-1", NOW)
    assert texts(lines, "Last time") == []
    assert lines == []


async def test_the_briefing_line_comes_from_the_hook(memory):
    speaker = owner()
    time = sense(memory, speaker)

    async def briefing(now: float) -> str | None:
        return "the briefing for 2026-11-06 is ready and unheard"

    lines = await day_lines(memory, speaker, time, briefing=briefing).lines("C-1", NOW)
    assert texts(lines, "Briefing ready") == [
        "the briefing for 2026-11-06 is ready and unheard"
    ]
