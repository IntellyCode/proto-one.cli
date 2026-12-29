import asyncio

import pytest
from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import Line, TypedMode
from jarvis.sdk.sdk_session import ConnectionTroubleError
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.turns import notices as notices_module
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.notices import Notices
from jarvis.turns.reply_task import ReplyTask
from jarvis.turns.turn_recorder import TurnRecorder
from tests.turns.fakes import (
    FakeConversationStore,
    FakeNoticeStore,
    FakeResponder,
    FakeSpeechOutput,
    FakeTurnLog,
    VirtualClock,
    notice,
    settle,
)


class Rig:
    """One reply task at a time, wired to fakes on a virtual clock."""

    def __init__(self):
        self.time = VirtualClock()
        self.bus = bus = EventBus(asyncio.get_running_loop())
        self.log = FakeTurnLog()
        self.speech_out = FakeSpeechOutput(self.time)
        self.typed = TypedMode()
        self.responder = FakeResponder(self.time, "The plan is settled.")
        self.notices = Notices(FakeNoticeStore(), bus)
        self.responder.notices = self.notices
        clock = ConversationClock(bus, FakeConversationStore(), self.log, self.time.now)
        self.recorder = TurnRecorder(self.log, bus, clock, "voice", self.time.now)
        self.done: list[ReplyTask] = []

    def reply(self, *words: str, **answers) -> ReplyTask:
        """Returns a reply to the typed lines `words`; with none, one about the notices."""
        now = self.time.now()
        return ReplyTask(
            self.speech_out,
            self.responder,
            self.recorder,
            self.notices,
            self.typed,
            self.time.now,
            self.done.append,
            "C-1",
            turns=[self.recorder.user("C-1", line, now) for line in words],
            lines=[Line(text=line, typed=True) for line in words],
            **answers,
        )

    async def run(self, *words: str, **answers) -> ReplyTask:
        """Runs `reply` to its end."""
        task = self.reply(*words, **answers)
        running = asyncio.create_task(task.run())
        await self.time.advance(3.0)
        await running
        return task

    async def news(self):
        """Makes one notice wait."""
        keeper = asyncio.create_task(self.notices.run())
        await settle()
        self.bus.publish(notice("status", self.time.now()))
        await settle()
        keeper.cancel()


def errors() -> tuple[list[str], int]:
    seen: list[str] = []
    return seen, logger.add(seen.append, level="ERROR")


async def test_the_reply_is_spoken_without_markup_and_the_turn_keeps_the_text_as_written():
    rig = Rig()
    rig.responder.reply = "The plan is **settled**."
    task = await rig.run("what is the plan")
    user, assistant = rig.log.records
    assert rig.responder.calls == [user]
    assert rig.speech_out.said == ["The plan is settled."]
    assert assistant.raw_text == "The plan is **settled**."
    assert assistant.utterance_id == task.reply_id
    assert rig.done == [task]


@pytest.mark.parametrize("reply, text", [("", ""), ("It rains.", "It rains.")])
async def test_a_failed_reply_keeps_what_was_said_and_is_recorded_interrupted(reply, text):
    rig = Rig()
    rig.responder.reply = reply
    rig.responder.error = RuntimeError("stream broke")
    seen, sink = errors()
    await rig.run("what is the weather")
    logger.remove(sink)
    _, assistant = rig.log.records
    assert (assistant.text, assistant.was_interrupted) == (text, True)
    assert any("stream broke" in error for error in seen)


async def test_the_usage_line_stays_silent_after_words():
    rig = Rig()
    rig.responder.error = UsagePausedError("Usage is spent.")
    await rig.run("go on")
    assert rig.speech_out.said == ["The plan is settled."]


async def test_a_reply_of_nothing_marks_the_answered_turn_off_the_record():
    rig = Rig()
    rig.responder.reply = "<|nothing|>"
    await rig.run("one", "two")
    assert [(r.speaker, r.off_record) for r in rig.log.records] == [("user", False), ("user", True)]


async def test_each_sentence_reaches_speech_with_its_line_and_opener():
    rig = Rig()
    rig.responder.reply, rig.responder.more = "**Sure.**", ["<|nothing|>", "Done."]
    rig.responder.speech_id, rig.responder.opener = "S1", True
    await rig.run("do it")
    assert [(c.text, c.speech_id, c.opener) for c in rig.speech_out.clauses] == [
        ("Sure.", "S1", True),
        ("Done.", "S1", False),
    ]
    assert rig.log.records[-1].opener_text == "Sure."
    assert rig.responder.lines == ["S1"]


@pytest.mark.parametrize("typed, channel", [(False, "voice"), (True, "text")])
async def test_the_turn_about_the_notices_is_proactive_on_the_channel_in_use(typed, channel):
    rig = Rig()
    rig.typed.on = typed
    rig.responder.inject_reply = "Told."
    await rig.run(source="agent_report")
    (turn,) = rig.log.records
    assert (turn.end_of_turn_mode, turn.source, turn.channel) == (
        "proactive",
        "agent_report",
        channel,
    )
    assert rig.responder.conversations == ["C-1"]
    assert rig.responder.ends == 1


async def test_a_nothing_answer_to_the_notices_writes_no_turn_and_is_reported_ended():
    rig = Rig()
    rig.responder.inject_reply = ""
    await rig.run()
    assert (rig.speech_out.said, rig.log.records, rig.responder.ends) == ([], [], 1)


async def test_news_that_cannot_sound_is_put_off():
    rig = Rig()
    await rig.news()

    async def broken(clauses, utterance_id):
        raise RuntimeError("speaker gone")

    rig.speech_out.say = broken
    seen, sink = errors()
    await rig.run()
    logger.remove(sink)
    assert any("speaker gone" in error for error in seen)
    assert (rig.responder.ends, rig.responder.cuts) == (0, [None])
    assert rig.notices.due(rig.time.now(), False) == []
    assert rig.notices.due(rig.time.now() + notices_module.RETRY_S, False)


async def test_news_put_off_by_a_failed_query_is_due_once_queries_succeed():
    rig = Rig()
    await rig.news()
    rig.responder.failing = True
    rig.responder.inject_reply, rig.responder.error = "", ConnectionTroubleError("down")
    await rig.run()
    assert rig.speech_out.said == []
    assert rig.notices.due(rig.time.now(), True) == []
    assert rig.notices.due(rig.time.now(), False)


async def test_a_stop_before_the_first_sound_writes_his_turn_and_reaches_the_responder():
    rig = Rig()
    rig.responder.delay_s = 2.0
    task = rig.reply("what is the plan")
    running = asyncio.create_task(task.run())
    await settle()
    await task.stop()
    await rig.time.advance(3.0)
    await running
    assert [r.speaker for r in rig.log.records] == ["user"]
    assert (rig.responder.stops, rig.responder.ends, rig.speech_out.said) == (1, 0, [])
