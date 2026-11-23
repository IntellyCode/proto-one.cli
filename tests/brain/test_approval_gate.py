import asyncio
import contextvars
from collections.abc import Awaitable, Callable

import pytest
from loguru import logger

from jarvis.brain.approval_gate import (
    CURRENT,
    EXPIRY_TICK_S,
    REFUSED,
    UNBOUND,
    ApprovalGate,
)
from jarvis.brain.confirmation import Confirmation
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.contracts import Heard, HeardRun
from jarvis.memory.person_store import OWNER as PERSON_OWNER
from tests.memory.samples import turn

EXPIRY_S = 60.0
OWNER = "Alex"


class FakeClock:
    """A clock a test moves by hand."""

    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        """Returns the time the test set."""
        return self.now


class Ticks:
    """A sleep that moves the clock by each jump and ends the loop when the jumps run out."""

    def __init__(self, clock: FakeClock, jumps: list[float]):
        self.clock = clock
        self.jumps = jumps
        self.seen: list[float] = []

    async def __call__(self, seconds: float):
        """Records the wait, moves the clock by the next jump, and ends the loop at the last."""
        self.seen.append(seconds)
        if not self.jumps:
            raise asyncio.CancelledError
        self.clock.now = self.jumps.pop(0)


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

    async def recent(self, n: int, before_ts: float | None = None):
        """Returns the last `n` held turns that start before `before_ts`, oldest first."""
        held = sorted(
            (one for one in self.turns if before_ts is None or one.t_start < before_ts),
            key=lambda one: one.t_start,
        )
        return held[-n:]


class FakeOwner:
    """`OwnerTurn` stand-in holding the turn ids the owner spoke."""

    def __init__(self, turns: FakeTurnLog, *own: str):
        self.turns = turns
        self.own = set(own)

    async def confirmation(self, read_ts: float, mode: str, window_s: float) -> Confirmation:
        """Returns the latest turn since `read_ts`, refused unless it is one of the owner's."""
        held = [
            *await self.turns.since(read_ts, "voice"),
            *await self.turns.since(read_ts, "text"),
        ]
        if not held:
            return Confirmation(turn_id=None, refusal="no answer")
        latest = max(held, key=lambda one: one.t_start)
        return Confirmation(turn_id=latest.turn_id, refusal=await self.refusal(latest.turn_id))

    async def refusal(self, turn_id: str | None) -> str | None:
        """Returns None for one of the owner's turns, and a guest's line for any other."""
        return None if turn_id in self.own else f'Guest 1 said "Yes." in turn {turn_id}'


class FakeReport:
    """A report that records each outcome and signals its arrival."""

    def __init__(self):
        self.lines: list[tuple[str, str]] = []
        self.arrived = asyncio.Event()

    async def __call__(self, task_id: str, line: str) -> str:
        """Records the outcome, signals it, and returns a fixed reply."""
        self.lines.append((task_id, line))
        self.arrived.set()
        return "Sent to K-1."


class FakeAsk:
    """Records each question the gate puts to System 1 and signals its arrival."""

    def __init__(self):
        self.calls: list[tuple[str, str | None, str, str, str]] = []
        self.arrived = asyncio.Event()

    async def __call__(
        self, task_id: str, core: str | None, text: str, question_id: str, action_id: str
    ) -> str:
        """Records the question, signals it, and returns a fixed reply."""
        self.calls.append((task_id, core, text, question_id, action_id))
        self.arrived.set()
        return "asked"


class FakeResolve:
    """Records each question the gate removes from its task."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def __call__(self, task_id: str, question_id: str) -> bool:
        """Records the removal and reports the question as open."""
        self.calls.append((task_id, question_id))
        return True


class Runner:
    """A staged call recording its runs and returning a fixed line."""

    def __init__(self, result: str = "sent", error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls = 0

    async def __call__(self) -> str:
        """Records the run and returns the fixed line, or raises the fixed error."""
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def make_gate(
    turns: FakeTurnLog,
    *own: str,
    clock: FakeClock | None = None,
    report: FakeReport | None = None,
    ask: FakeAsk | None = None,
    resolve: FakeResolve | None = None,
    sleep: Ticks | None = None,
    confirm: str = "strict",
) -> ApprovalGate:
    """Returns a gate over the fakes with a hand-moved clock, a recording ask and report."""
    return ApprovalGate(
        turns,
        FakeOwner(turns, *own),
        OWNER,
        expiry_s=EXPIRY_S,
        confirm=confirm,
        report=report or FakeReport(),
        ask=ask or FakeAsk(),
        resolve=resolve or FakeResolve(),
        clock=clock or FakeClock(0.0),
        **({} if sleep is None else {"sleep": sleep}),
    )


def stage(gate: ApprovalGate, readback: str, runner: Callable[[], Awaitable[str]]) -> str:
    """Stages `runner` for `readback` as a call of task K-1."""
    CURRENT.set(("K-1", "Core 2"))
    return gate.stage(readback, runner)


def question_of(gate: ApprovalGate, action_id: str) -> str:
    """Returns the id of the question the gate put for `action_id`."""
    return gate._staged[action_id].question_id


def user_turn(turn_id: str, t_start: float, channel: str = "text"):
    """Returns a user turn of `channel` that starts at `t_start`."""
    return turn(turn_id, "C-1", t_start, "Yes.", speaker="user", channel=channel)


async def call(gate: ApprovalGate, name: str, args: dict | None = None) -> str:
    handler = next(definition.handler for definition in gate.tools() if definition.name == name)
    result = await handler(args or {})
    return result["content"][0]["text"]


NOTHING = (
    "No staged action waits for Alex's yes now; a staged send or delete reaches you as an "
    "[Approval] line."
)
UNBOUND_LINE = UNBOUND.format(owner=OWNER)


def approved(readback: str) -> str:
    return (
        f"Approved: «{readback}» runs now. Its outcome comes back to you as the task's next "
        "result."
    )


async def test_the_owners_first_turn_after_the_read_back_approves():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 113.0, channel="voice"))
    report = FakeReport()
    gate = make_gate(turns, "T-2", clock=clock, report=report)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    reply = await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert reply == approved("Send to Anna: the slides.")
    assert report.lines == [("K-1", f"{action_id} done: sent")]
    assert runner.calls == 1


async def test_a_guest_turn_after_the_read_back_refuses():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("G-1", 120.0))
    report = FakeReport()
    gate = make_gate(turns, "T-5", clock=clock, report=report)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    reply = await call(gate, "confirm_action")

    assert reply == REFUSED.format(owner=OWNER)
    assert action_id in gate._staged
    assert runner.calls == 0


async def test_the_owners_yes_after_a_guests_yes_approves():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("G-1", 120.0))
    report = FakeReport()
    gate = make_gate(turns, "T-2", clock=clock, report=report)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0
    await call(gate, "confirm_action")
    turns.turns.append(user_turn("T-2", 125.0, channel="voice"))

    reply = await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert reply == approved("Send to Anna: the slides.")
    assert runner.calls == 1


async def test_a_typed_yes_after_a_guests_yes_approves():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("G-1", 120.0, channel="voice"))
    report = FakeReport()
    gate = make_gate(turns, clock=clock, report=report)
    gate._owner = OwnerTurn(ReplayTurns(turns), ReplaySpeakers({}))
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0
    await call(gate, "confirm_action")
    turns.turns.append(user_turn("T-2", 125.0))

    reply = await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert reply == approved("Send to Anna: the slides.")
    assert runner.calls == 1


async def test_a_no_after_a_refused_yes_drops_the_action():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("G-1", 120.0))
    gate = make_gate(turns, "T-2", clock=clock)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0
    await call(gate, "confirm_action")
    turns.turns.append(user_turn("T-2", 125.0, channel="voice"))

    reply = await call(gate, "drop_action")

    assert reply == "Dropped «Send to Anna: the slides.»; the task hears it."
    assert action_id not in gate._staged
    assert runner.calls == 0


async def test_a_guests_remark_after_the_owners_yes_waits():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 115.0, channel="voice"), user_turn("G-1", 120.0))
    gate = make_gate(turns, "T-2", clock=clock)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    reply = await call(gate, "confirm_action")

    assert reply == REFUSED.format(owner=OWNER)
    assert action_id in gate._staged
    assert runner.calls == 0


async def test_the_owners_no_after_his_yes_declines():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(
        user_turn("T-2", 115.0, channel="voice"), user_turn("T-3", 120.0, channel="voice")
    )
    report = FakeReport()
    gate = make_gate(turns, "T-2", "T-3", clock=clock, report=report)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    reply = await call(gate, "drop_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert reply == "Dropped «Send to Anna: the slides.»; the task hears it."
    assert action_id not in gate._staged
    assert runner.calls == 0


class ReplayTurns:
    """`TurnLog` stand-in over a `FakeTurnLog`, adding lookup by turn id."""

    def __init__(self, log: FakeTurnLog):
        self._log = log

    async def since(self, ts: float, channel: str):
        """Returns the held user turns of `channel` that start after `ts`, in start order."""
        return await self._log.since(ts, channel)

    async def get(self, turn_id: str):
        """Returns the held turn with `turn_id`, or None."""
        return next((one for one in self._log.turns if one.turn_id == turn_id), None)

    async def recent(self, n: int, before_ts: float | None = None):
        """Returns the last `n` held turns that start before `before_ts`, oldest first."""
        return await self._log.recent(n, before_ts)


class ReplaySpeakers:
    """`SpeakerRuns` stand-in returning the `Heard` of each utterance id."""

    short_run_s = 1.5

    def __init__(self, heard: dict[str, Heard]):
        self._heard = heard

    async def written(self):
        """Returns at once; every turn is written."""

    def covered(self, turn_id: str):
        """Returns no covered runs."""
        return None

    def of(self, utterance_id: str | None):
        """Returns the `Heard` of `utterance_id`, or None."""
        return self._heard.get(utterance_id)


def alex(band: str, score_text: str, speech_s: float) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id=PERSON_OWNER,
                display="Alex",
                band=band,
                text=score_text,
                start_ts=0.0,
                end_ts=speech_s,
                speech_s=speech_s,
            )
        ]
    )


async def test_a_tentative_yes_waits_and_the_known_yes_after_it_approves():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(
        turn("T-2", "C-1", 130.0, "Yes, go ahead.", speaker="user", channel="voice",
             utterance_id="U-2")
    )
    speakers = ReplaySpeakers({"U-2": alex("tentative", "Yes, go ahead.", 1.05)})
    report = FakeReport()
    gate = make_gate(turns, clock=clock, report=report)
    gate._owner = OwnerTurn(ReplayTurns(turns), speakers)
    runner = Runner()
    action_id = stage(gate, "Type the message to Matthew.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 132.0

    first = await call(gate, "confirm_action")

    assert first == REFUSED.format(owner=OWNER)
    assert action_id in gate._staged
    assert runner.calls == 0

    later = "Yes, Jarvis, go ahead and send it, it's allowed, I approve."
    turns.turns.append(
        turn("T-4", "C-1", 150.0, later, speaker="user", channel="voice", utterance_id="U-4")
    )
    speakers._heard["U-4"] = alex("known", later, 3.6)
    clock.now = 155.0

    second = await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert second == approved("Type the message to Matthew.")
    assert runner.calls == 1


@pytest.mark.parametrize("confirm", ["general", "strict"])
async def test_a_tentative_yes_after_the_owners_own_turn_approves_in_general_mode(confirm: str):
    clock = FakeClock(100.0)
    request = "Send the slides to Anna, please."
    turns = FakeTurnLog(
        turn("T-0", "C-1", 105.0, request, speaker="user", channel="voice", utterance_id="U-0"),
        turn("T-2", "C-1", 130.0, "Yes.", speaker="user", channel="voice", utterance_id="U-2"),
    )
    speakers = ReplaySpeakers(
        {"U-0": alex("known", request, 3.0), "U-2": alex("tentative", "Yes.", 1.2)}
    )
    report = FakeReport()
    gate = make_gate(turns, clock=clock, report=report, confirm=confirm)
    gate._owner = OwnerTurn(ReplayTurns(turns), speakers)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 132.0

    reply = await call(gate, "confirm_action")

    if confirm == "general":
        await asyncio.wait_for(report.arrived.wait(), 1)
        assert reply == approved("Send to Anna: the slides.")
        assert runner.calls == 1
    else:
        assert reply == REFUSED.format(owner=OWNER)
        assert runner.calls == 0


async def test_a_confirm_before_the_read_back_waits():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 120.0))
    gate = make_gate(turns, "T-2", clock=clock)
    runner = Runner()
    stage(gate, "Send to Anna: the slides.", runner)
    clock.now = 130.0

    reply = await call(gate, "confirm_action")

    assert reply == UNBOUND_LINE
    assert runner.calls == 0
    assert await call(gate, "confirm_action") == reply


async def test_two_staged_actions_are_presented_one_at_a_time():
    ask = FakeAsk()
    gate = make_gate(FakeTurnLog(), ask=ask)
    first = stage(gate, "Delete the 3 pm meeting.", Runner())
    second = stage(gate, "Send to Anna: the slides.", Runner())
    await asyncio.wait_for(ask.arrived.wait(), 1)

    assert [call_[4] for call_ in ask.calls] == [first]
    assert gate._staged[second].put_ts is None

    ask.arrived.clear()
    await call(gate, "drop_action")
    await asyncio.wait_for(ask.arrived.wait(), 1)

    assert [call_[4] for call_ in ask.calls] == [first, second]


async def test_a_send_queued_behind_a_confirmed_discard_is_read_back_next():
    clock = FakeClock(100.0)
    ask = FakeAsk()
    gate = make_gate(FakeTurnLog(user_turn("T-2", 120.0)), "T-2", clock=clock, ask=ask)
    discard = stage(gate, "Discard the draft to info@example.org.", Runner())
    send = stage(gate, "Send to Maya: hello.", Runner())
    await asyncio.wait_for(ask.arrived.wait(), 1)
    gate.present(question_of(gate, discard), "T-1", 111.0)
    clock.now = 130.0

    ask.arrived.clear()
    await call(gate, "confirm_action")
    await asyncio.wait_for(ask.arrived.wait(), 1)

    assert [call_[4] for call_ in ask.calls] == [discard, send]


async def test_a_confirm_names_the_action_from_the_gates_record():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 120.0))
    report = FakeReport()
    gate = make_gate(turns, "T-2", clock=clock, report=report)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    reply = await call(gate, "confirm_action", {"action_id": "A-01ARZ3NDEKTSV4RRFFQ69G5FAV"})
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert reply == approved("Send to Anna: the slides.")
    assert runner.calls == 1


async def test_the_clock_ends_an_expired_action():
    clock = FakeClock(100.0)
    ticks = Ticks(clock, [100.0 + EXPIRY_S + 1.0])
    report = FakeReport()
    resolve = FakeResolve()
    gate = make_gate(FakeTurnLog(), clock=clock, report=report, resolve=resolve, sleep=ticks)
    action_id = stage(gate, "Delete the 3 pm meeting.", Runner())
    qid = question_of(gate, action_id)

    with pytest.raises(asyncio.CancelledError):
        await gate.run()
    await asyncio.wait_for(report.arrived.wait(), 1)
    await gate.close()

    assert ticks.seen == [EXPIRY_TICK_S, EXPIRY_TICK_S]
    assert resolve.calls == [("K-1", qid)]
    assert action_id not in gate._staged
    assert report.lines[0][1].startswith(f"{action_id} expired")


async def test_drop_action_removes_it():
    report = FakeReport()
    gate = make_gate(FakeTurnLog(), report=report)
    runner = Runner()
    stage(gate, "Send to Anna: the slides.", runner)

    assert await call(gate, "drop_action") == (
        "Dropped «Send to Anna: the slides.»; the task hears it."
    )
    await asyncio.wait_for(report.arrived.wait(), 1)
    assert await call(gate, "drop_action") == NOTHING
    assert runner.calls == 0


async def test_a_declined_action_logs_that_it_was_not_submitted():
    report = FakeReport()
    gate = make_gate(FakeTurnLog(), report=report)
    action_id = stage(gate, "Send to Anna: the slides.", Runner())
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        await call(gate, "drop_action")
    finally:
        logger.remove(sink)
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert any(f"Action {action_id} not submitted" in line for line in lines)


async def test_a_failing_run_reports_the_error():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 120.0))
    report = FakeReport()
    gate = make_gate(turns, "T-2", clock=clock, report=report)
    runner = Runner(error=RuntimeError("boom"))
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    assert report.lines == [("K-1", f"{action_id} failed: boom")]


async def test_a_timed_out_run_reports_that_it_may_have_run():
    clock = FakeClock(100.0)
    turns = FakeTurnLog(user_turn("T-2", 120.0))
    report = FakeReport()
    gate = make_gate(turns, "T-2", clock=clock, report=report)
    runner = Runner(error=TimeoutError())
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 130.0

    await call(gate, "confirm_action")
    await asyncio.wait_for(report.arrived.wait(), 1)

    line = report.lines[0][1]
    assert "timed out, and the action may have run" in line
    assert "Sent mailbox" in line
    assert "list or search tool" in line


async def test_end_task_removes_the_actions_of_that_task_alone():
    report = FakeReport()
    resolve = FakeResolve()
    gate = make_gate(FakeTurnLog(), report=report, resolve=resolve)
    first_id = stage(gate, "Send to Anna: the slides.", Runner())
    qid = question_of(gate, first_id)
    CURRENT.set(("K-2", None))
    second_id = gate.stage("Send to Anna.", Runner())

    assert gate.end_task("K-1") == 1
    assert first_id not in gate._staged
    assert second_id in gate._staged
    assert resolve.calls == [("K-1", qid)]

    await gate.close()

    assert report.lines == []


async def test_staging_outside_a_bound_call_raises():
    gate = make_gate(FakeTurnLog())

    with pytest.raises(RuntimeError):
        contextvars.Context().run(gate.stage, "x", Runner())


async def test_an_unheard_question_is_offered_once_more():
    ask = FakeAsk()
    gate = make_gate(FakeTurnLog(), ask=ask)
    action_id = stage(gate, "Send to Anna: the slides.", Runner())
    await asyncio.wait_for(ask.arrived.wait(), 1)
    first = question_of(gate, action_id)
    ask.arrived.clear()

    gate.unpresented(first)
    await asyncio.wait_for(ask.arrived.wait(), 1)
    second = question_of(gate, action_id)
    ask.arrived.clear()
    gate.unpresented(second)
    await asyncio.sleep(0)

    assert len(ask.calls) == 2
    assert second != first
    assert ask.calls[1][3] == second


def guest(text: str, speech_s: float) -> Heard:
    return Heard(
        runs=[
            HeardRun(
                person_id="PN-G",
                display="Guest 1",
                band="unknown",
                text=text,
                start_ts=0.0,
                end_ts=speech_s,
                speech_s=speech_s,
            )
        ]
    )


async def test_general_mode_refuses_when_only_a_guest_said_yes():
    clock = FakeClock(100.0)
    request = "Send the slides to Anna, please."
    turns = FakeTurnLog(
        turn("T-0", "C-1", 105.0, request, speaker="user", channel="voice", utterance_id="U-0"),
        turn("T-2", "C-1", 115.0, "Hmm, let me think.", speaker="user", channel="voice",
             utterance_id="U-2"),
        turn("T-3", "C-1", 120.0, "Yes, send it.", speaker="user", channel="voice",
             utterance_id="U-3"),
    )
    speakers = ReplaySpeakers(
        {
            "U-0": alex("known", request, 3.0),
            "U-2": alex("tentative", "Hmm, let me think.", 1.4),
            "U-3": guest("Yes, send it.", 1.0),
        }
    )
    gate = make_gate(turns, clock=clock, confirm="general")
    gate._owner = OwnerTurn(ReplayTurns(turns), speakers)
    runner = Runner()
    action_id = stage(gate, "Send to Anna: the slides.", runner)
    gate.present(question_of(gate, action_id), "T-1", 111.0)
    clock.now = 122.0

    reply = await call(gate, "confirm_action")
    await asyncio.sleep(0.05)

    assert reply == REFUSED.format(owner=OWNER)
    assert runner.calls == 0


async def test_general_mode_counts_the_owners_turn_before_the_read_back_within_the_window():
    request = "Send the slides to Anna, please."

    async def reply_after(request_ts: float) -> str:
        clock = FakeClock(100.0 + EXPIRY_S + 20.0)
        turns = FakeTurnLog(
            turn("T-0", "C-1", request_ts, request, speaker="user", channel="voice",
                 utterance_id="U-0"),
            turn("T-2", "C-1", 130.0 + EXPIRY_S + 20.0, "Yes.", speaker="user", channel="voice",
                 utterance_id="U-2"),
        )
        speakers = ReplaySpeakers(
            {"U-0": alex("known", request, 3.0), "U-2": alex("tentative", "Yes.", 1.2)}
        )
        gate = make_gate(turns, clock=clock, confirm="general")
        gate._owner = OwnerTurn(ReplayTurns(turns), speakers)
        action_id = stage(gate, "Send to Anna: the slides.", Runner())
        gate.present(question_of(gate, action_id), "T-1", 111.0 + EXPIRY_S + 20.0)
        clock.now = 132.0 + EXPIRY_S + 20.0
        return await call(gate, "confirm_action")

    assert await reply_after(request_ts=105.0 + EXPIRY_S + 15.0) == approved(
        "Send to Anna: the slides."
    )
    assert await reply_after(request_ts=105.0) == REFUSED.format(owner=OWNER)
