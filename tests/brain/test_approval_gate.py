import asyncio

from jarvis.brain.approval_gate import ApprovalGate
from jarvis.brain.owner_turn import OwnerTurn
from tests.memory.samples import turn

OWNER = "Alex"


class FakeClock:
    """A clock a test moves by hand."""

    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        """Returns the time the test set."""
        return self.now


class FakeTurnLog:
    """`TurnLog` stand-in holding the user turns after a timestamp, in start order."""

    def __init__(self, *turns):
        self.turns = list(turns)

    async def since(self, ts: float, channel: str):
        """Returns the held user turns of `channel` that start after `ts`, in start order."""
        return sorted(
            (one for one in self.turns if one.channel == channel and one.t_start > ts),
            key=lambda one: one.t_start,
        )


class FakeReport:
    """A report that records each outcome and signals its arrival."""

    def __init__(self):
        self.lines: list[str] = []
        self.arrived = asyncio.Event()

    async def __call__(self, line: str):
        """Records the outcome and signals it."""
        self.lines.append(line)
        self.arrived.set()


def user(turn_id: str, t_start: float, text: str = "Yes.", channel: str = "voice"):
    return turn(turn_id, "C-1", t_start, text, speaker="user", channel=channel)


def make_gate(turns: FakeTurnLog, report: FakeReport) -> ApprovalGate:
    return ApprovalGate(OwnerTurn(turns), OWNER, report, FakeClock(100.0))


def by_name(gate: ApprovalGate, name: str):
    return next(definition for definition in gate.tools() if definition.name == name)


def text_of(result: dict) -> str:
    return result["content"][0]["text"]


async def sent(line: str = "Sent.") -> str:
    return line


async def test_the_owners_first_turn_after_the_read_back_sends():
    turns, report = FakeTurnLog(), FakeReport()
    gate = make_gate(turns, report)
    gate.stage("Mail to Maya: Hello.", sent)
    turns.turns.append(user("T-1", 120.0))
    result = text_of(await by_name(gate, "confirm_action").handler({}))
    assert result.startswith("Approved: «Mail to Maya: Hello.» runs now")
    await asyncio.wait_for(report.arrived.wait(), 1.0)
    assert report.lines == ["The send «Mail to Maya: Hello.» is done: Sent."]


async def test_a_typed_yes_sends():
    turns, report = FakeTurnLog(user("T-1", 120.0, channel="text")), FakeReport()
    gate = make_gate(turns, report)
    gate.stage("Mail to Maya: Hello.", sent)
    assert text_of(await by_name(gate, "confirm_action").handler({})).startswith("Approved:")


async def test_a_confirm_before_any_answer_waits():
    gate = make_gate(FakeTurnLog(), FakeReport())
    gate.stage("Mail to Maya: Hello.", sent)
    result = text_of(await by_name(gate, "confirm_action").handler({}))
    assert result == "Alex has yet to answer the read-back; wait for his words."


async def test_the_latest_turn_after_the_read_back_confirms():
    turns = FakeTurnLog(user("T-1", 120.0), user("T-2", 130.0, "Yes, send it."))
    gate = make_gate(turns, FakeReport())
    gate.stage("Mail to Maya: Hello.", sent)
    result = text_of(await by_name(gate, "confirm_action").handler({}))
    assert result.startswith("Approved: «Mail to Maya: Hello.»")
    again = text_of(await by_name(gate, "confirm_action").handler({}))
    assert again == "No send waits for Alex's yes now."


async def test_a_confirm_with_nothing_staged_says_so():
    gate = make_gate(FakeTurnLog(), FakeReport())
    result = text_of(await by_name(gate, "confirm_action").handler({}))
    assert result == "No send waits for Alex's yes now."


async def test_one_yes_sends_every_staged_send():
    turns, report = FakeTurnLog(user("T-1", 120.0)), FakeReport()
    gate = make_gate(turns, report)
    gate.stage("Mail to Maya.", sent)
    gate.stage("WhatsApp to Sam.", sent)
    result = text_of(await by_name(gate, "confirm_action").handler({}))
    assert "«Mail to Maya.» «WhatsApp to Sam.»" in result
    for _ in range(10):
        await asyncio.sleep(0)
    assert len(report.lines) == 2


async def test_drop_action_removes_every_staged_send():
    gate = make_gate(FakeTurnLog(user("T-1", 120.0)), FakeReport())
    gate.stage("Mail to Maya:\nHello.", sent)
    result = text_of(await by_name(gate, "drop_action").handler({}))
    assert result == "Dropped: «Mail to Maya: / Hello.»"
    confirm = text_of(await by_name(gate, "confirm_action").handler({}))
    assert confirm == "No send waits for Alex's yes now."


async def test_a_failing_send_reports_the_error():
    turns, report = FakeTurnLog(user("T-1", 120.0)), FakeReport()
    gate = make_gate(turns, report)

    async def fails() -> str:
        raise RuntimeError("Mail is closed")

    gate.stage("Mail to Maya.", fails)
    await by_name(gate, "confirm_action").handler({})
    await asyncio.wait_for(report.arrived.wait(), 1.0)
    assert report.lines == ["The send «Mail to Maya.» failed: Mail is closed"]


async def test_a_timed_out_send_reports_that_it_may_have_gone():
    turns, report = FakeTurnLog(user("T-1", 120.0)), FakeReport()
    gate = make_gate(turns, report)

    async def slow() -> str:
        raise TimeoutError

    gate.stage("Mail to Maya.", slow)
    await by_name(gate, "confirm_action").handler({})
    await asyncio.wait_for(report.arrived.wait(), 1.0)
    assert report.lines[0].startswith("The send «Mail to Maya.» timed out and may have gone.")


async def test_an_outcome_at_shutdown_is_logged_alone():
    turns, report = FakeTurnLog(user("T-1", 120.0)), FakeReport()
    gate = make_gate(turns, report)
    release = asyncio.Event()

    async def waits() -> str:
        await release.wait()
        return "Sent."

    gate.stage("Mail to Maya.", waits)
    await by_name(gate, "confirm_action").handler({})
    closing = asyncio.create_task(gate.close())
    await asyncio.sleep(0)
    release.set()
    await closing
    assert report.lines == []
