from jarvis.brain.provenance import TRACE_K, Provenance
from jarvis.contracts import Memory, Person, RecalledItem
from tests.memory.samples import turn
from tests.sleep.samples import task

DAYS = {1000.0: "Tuesday 4 November", 2000.0: "Wednesday 5 November"}
VARGA = Person(person_id="PN-L", name="Varga", guest_number=None, created_ts=1.0,
               last_spoken_ts=None)
K_1 = task("K-1", "T-1", "What does Knight say about ambiguity?",
           sources=["wiki/sources/knight.md"])
K_2 = task("K-2", "T-1", "Where is Berlin?", sources=["wiki/berlin.md"])


class FakeRetriever:
    """Returns fixed recalled items and records each `recall_deep` call."""

    def __init__(self, items: list[RecalledItem]):
        self.items = items
        self.calls: list[tuple] = []

    async def recall_deep(self, query, since, until, k=20, *, present=None, turn_text=""):
        """Records the call and returns the fixed items."""
        self.calls.append((query, since, until, k, present, turn_text))
        return self.items


class FakeMemories:
    """Returns the stored memories in the order of the ids."""

    def __init__(self, memories: list[Memory]):
        self.by_id = {memory.id: memory for memory in memories}

    async def get(self, ids: list[str]) -> list[Memory]:
        """Returns the memories with `ids`."""
        return [self.by_id[memory_id] for memory_id in ids if memory_id in self.by_id]


class FakeTurns:
    """Returns the stored turns by id."""

    def __init__(self, turns):
        self.by_id = {record.turn_id: record for record in turns}

    async def get(self, turn_id: str):
        """Returns the turn with `turn_id`, or None when it is absent."""
        return self.by_id.get(turn_id)


class FakeTasks:
    """Returns the stored worker tasks by id."""

    def __init__(self, tasks):
        self.by_id = {record.task_id: record for record in tasks}

    async def get(self, task_id: str):
        """Returns the task with `task_id`, or None when it is absent."""
        return self.by_id.get(task_id)


class FakePersons:
    """Returns the stored persons by id."""

    def __init__(self, persons: list[Person]):
        self.by_id = {person.person_id: person for person in persons}

    async def get(self, person_id: str) -> Person | None:
        """Returns the person with `person_id`, or None when it is absent."""
        return self.by_id.get(person_id)


def memory(kind: str, text: str, attrs: dict | None = None,
           source_turn_ids: list[str] | None = None,
           memory_id: str | None = None) -> Memory:
    return Memory(
        id=memory_id or f"M-{kind.upper()}",
        kind=kind,
        text=text,
        attrs=attrs or {},
        importance=0.5,
        last_accessed_ts=0.0,
        created_ts=0.0,
        valid_from=None,
        valid_to=None,
        supersedes_id=None,
        status="active",
        source_turn_ids=source_turn_ids or [],
        scope=None,
    )


def item(ref: str, source: str, text: str, created_ts: float = 0.0) -> RecalledItem:
    return RecalledItem(
        ref=ref,
        source=source,
        kind="memory" if source == "memory" else "turn",
        text=text,
        created_ts=created_ts,
        confidence=0.7,
        score=1.0,
    )


def provenance(items, *, memories=(), turns=(), tasks=(), persons=()) -> Provenance:
    return Provenance(
        FakeRetriever(items),
        FakeMemories(list(memories)),
        FakeTurns(list(turns)),
        FakeTasks(list(tasks)),
        FakePersons(list(persons)),
        lambda ts: DAYS.get(ts, "some day"),
    )


async def test_a_gist_traces_to_its_page_and_task():
    gist = memory(
        "gist",
        "Knight's ambiguity is a range of probabilities.",
        attrs={"page": "wiki/sources/knight.md", "origin": "worker:K-1", "source": "worker"},
    )
    lines = await provenance(
        [item("M-GIST", "memory", gist.text)], memories=[gist], tasks=[K_1]
    ).trace("ambiguity", {}, "why do you believe that")
    assert lines == [
        "gist M-GIST: Knight's ambiguity is a range of probabilities. | from the page "
        "wiki/sources/knight.md, read for task K-1: What does Knight say about ambiguity?"
    ]


async def test_a_fact_traces_to_its_first_source_turn_and_speaker():
    said = turn("T-1", "C-1", 1000.0, "I drink green tea.", speaker="user", person_id="PN-L")
    fact = memory("fact", "Denis drinks green tea.", source_turn_ids=["T-1", "T-2"])
    lines = await provenance(
        [item("M-FACT", "memory", fact.text)],
        memories=[fact],
        turns=[said],
        persons=[VARGA],
    ).trace("green tea", {}, "why do you believe that")
    assert lines == [
        "fact M-FACT: Denis drinks green tea. | from a conversation on Tuesday 4 November, "
        "said by Varga"
    ]


async def test_a_worker_fact_traces_to_the_task_and_its_sources():
    fact = memory(
        "fact", "Berlin is in Germany.", attrs={"origin": "worker:K-2", "source": "worker"}
    )
    lines = await provenance(
        [item("M-FACT", "memory", fact.text)], memories=[fact], tasks=[K_2]
    ).trace("Berlin", {}, "why do you believe that")
    assert lines == [
        "fact M-FACT: Berlin is in Germany. | from task K-2 (Where is Berlin?), "
        "sources: wiki/berlin.md"
    ]


async def test_a_turn_hit_traces_to_its_date_and_speaker():
    said = turn("T-1", "C-1", 2000.0, "I read the Knight paper.", speaker="user",
                person_id="PN-L")
    lines = await provenance(
        [item("T-1", "turn", "Varga: I read the Knight paper.")],
        turns=[said],
        persons=[VARGA],
    ).trace("Knight paper", {}, "why do you believe that")
    assert lines == [
        "turn T-1: Varga: I read the Knight paper. | from a conversation on "
        "Wednesday 5 November, said by Varga"
    ]


async def test_a_day_rollup_traces_to_its_first_cited_episode():
    first = memory(
        "episode", "Denis compared two papers.", attrs={"conversation_id": "C-1",
                                                        "t_start": 2000.0},
        memory_id="M-EP1",
    )
    second = memory(
        "episode", "Denis read the Knight page.", attrs={"conversation_id": "C-2",
                                                         "t_start": 1000.0},
        memory_id="M-EP2",
    )
    rollup = memory(
        "episode",
        "Denis spent the day on ambiguity.",
        attrs={"day": "2026-11-12", "episode_ids": ["M-EP1", "M-EP2"],
               "evidence_refs": ["M-EP1", "M-EP2"], "source": "conversation"},
        memory_id="M-DAY",
    )
    lines = await provenance(
        [item("M-DAY", "memory", rollup.text)], memories=[rollup, first, second]
    ).trace("ambiguity", {}, "why do you believe that")
    assert lines == [
        "episode M-DAY: Denis spent the day on ambiguity. | from a day of conversations on "
        "Wednesday 5 November"
    ]


async def test_a_day_rollup_with_lost_refs_falls_back_to_its_source():
    rollup = memory(
        "episode",
        "Denis spent the day on ambiguity.",
        attrs={"day": "2026-11-12", "episode_ids": ["M-GONE"],
               "evidence_refs": ["M-GONE", "M-ALSO-GONE"], "source": "conversation"},
        memory_id="M-DAY",
    )
    lines = await provenance(
        [item("M-DAY", "memory", rollup.text)], memories=[rollup]
    ).trace("ambiguity", {}, "why do you believe that")
    assert lines == [
        "episode M-DAY: Denis spent the day on ambiguity. | from conversation"
    ]


async def test_the_memory_text_is_whole():
    text = "Ambiguity " * 200
    gist = memory("gist", text)
    [line] = await provenance(
        [item("M-GIST", "memory", gist.text)], memories=[gist]
    ).trace("ambiguity", {}, "why do you believe that")
    assert line == f"gist M-GIST: {text} | from unknown source"


async def test_present_and_turn_text_reach_recall_deep():
    retriever = FakeRetriever([])
    prov = Provenance(
        retriever,
        FakeMemories([]),
        FakeTurns([]),
        FakeTasks([]),
        FakePersons([]),
        lambda ts: "some day",
    )
    present = {"owner": "known"}
    assert await prov.trace("green tea", present, "why do you believe that") == []
    assert retriever.calls == [
        ("green tea", None, None, TRACE_K, present, "why do you believe that")
    ]
