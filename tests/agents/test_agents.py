import asyncio
import json
import time

import pytest

from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentAsked, AgentChanged, AgentFinished, AgentOutput, Notice
from jarvis.sdk.assistant_text import AssistantText
from tests.agents.conftest import Rig
from tests.agents.fakes import FOLD, HOLD, SESSION_ID, FakeAgentGateway, query, tool_query


async def settle(count: int = 5):
    for _ in range(count):
        await asyncio.sleep(0)


async def until(condition, tries: int = 200):
    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition never held")


def events(rig: Rig, *types):
    subscription = rig.bus.subscribe(*types)
    held = subscription._events
    return held


async def test_a_started_agent_runs_reports_and_idles(rig: Rig):
    found = events(rig, AgentFinished, AgentChanged)
    rig.gateway.script(tool_query("Read", "The report."))
    record = await rig.agents.start("Research tea", name="tea", title=" Tea prices ")
    await until(lambda: record.status == "idle")
    assert (record.title, record.heading) == ("Tea prices", "Tea prices")
    assert record.report == "The report."
    assert record.session_id == SESSION_ID
    kinds = [entry.kind for entry in await rig.agents.entries(record.agent_id)]
    assert kinds == ["tool_call", "tool_result", "text"]
    finished = [e for e in found if isinstance(e, AgentFinished)]
    assert [(e.name, e.report) for e in finished] == [("tea", "The report.")]
    changes = [(e.status, e.running_count) for e in found if isinstance(e, AgentChanged)]
    assert changes == [("starting", 1), ("running", 1), ("idle", 0)]
    assert rig.gateway.sessions[0].closed and record.ended_ts is not None


async def test_the_session_opens_with_the_fence_and_no_send_tool(rig: Rig):
    rig.gateway.script(query("ok"))
    record = await rig.agents.start("Research tea")
    await until(lambda: record.status == "idle")
    [opened] = rig.gateway.opens
    assert (opened["effort"], opened["model"]) == ("medium", "sonnet")
    assert opened["toolset"].names() == ["calendar_events", "mail_read", "escalate"]
    assert opened["fenced_tools"] == ["mail_send", "safari_click"]
    assert opened["resume"] is None
    assert opened["cwd"] == rig.paths.data_dir / "run" / "agents"
    assert opened["add_dirs"] == [rig.paths.wiki_dir, rig.paths.workspace_dir]
    assert opened["settings"].parent == rig.paths.data_dir / "run" / "policy"


async def test_a_stored_record_with_extra_fields_loads(rig: Rig):
    store = rig.paths.data_dir / "agents" / "agents.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(
        json.dumps(
            [
                {
                    "agent_id": "a" * 32,
                    "name": "old",
                    "task": "T",
                    "model": "opus",
                    "effort": "high",
                    "status": "idle",
                    "started_ts": 1.0,
                    "retired_field": 3,
                }
            ]
        )
    )
    rig.make()
    assert rig.agents.record("a" * 32).name == "old"


def test_agents_run_sixteen_at_once_by_default():
    assert AgentsConfig().max_running == 16


async def test_the_system_prompt_holds_the_whole_memory_and_the_brief(rig: Rig):
    rig.gateway.script(query("ok"))
    record = await rig.agents.start("Research tea")
    await until(lambda: record.status == "idle")
    prompt = rig.gateway.opens[0]["system_prompt"].read_text()
    assert "Jarvis's agents" in prompt
    assert "A decision belongs to whoever holds the knowledge" in prompt
    assert "{include" not in prompt
    assert "## Facts\n- Likes tea." in prompt
    assert "## Standing preferences\n- Short answers." in prompt
    assert "# How you speak and act by default\n\n- when muting: say nothing." in prompt
    assert "# What you remember about Alex\n\n" in prompt
    assert "Yesterday" in prompt and "## Mistakes" in prompt
    assert prompt.rstrip().endswith("## Your brief\n\nResearch tea")


async def test_a_message_during_a_running_query_queues_and_the_agent_stays_running(rig: Rig):
    rig.gateway.script([HOLD, *query("one")], query("two"))
    record = await rig.agents.start("Task")
    session = rig.gateway.sessions[0]
    await rig.agents.message(record.agent_id, "also check Y")
    assert session.prompts[1] == "[Alex] also check Y"
    session.release()
    await until(lambda: record.status == "idle")
    assert record.report == "two"
    entries = await rig.agents.entries(record.agent_id)
    messages = [e for e in entries if e.kind == "message"]
    assert [(e.sender, e.text) for e in messages] == [("owner", "also check Y")]


async def test_a_message_the_process_folds_into_the_running_turn_leaves_the_agent_idle(rig: Rig):
    rig.gateway.script([HOLD, *query("both")], FOLD)
    record = await rig.agents.start("Task")
    await settle()
    await rig.agents.message(record.agent_id, "also check Y")
    session = rig.gateway.sessions[0]
    assert session.prompts[1] == "[Alex] also check Y"
    session.release()
    await until(lambda: record.status == "idle")
    assert record.report == "both" and session.closed


async def test_a_message_to_a_starting_agent_waits_for_the_open_and_goes_in(rig: Rig):
    opening = asyncio.Event()
    real_open = FakeAgentGateway.open_agent

    async def slow_open(self, *args, **kwargs):
        await opening.wait()
        return await real_open(self, *args, **kwargs)

    rig.gateway.script([HOLD, *query("one")], query("two"))
    rig.gateway.open_agent = slow_open.__get__(rig.gateway)
    starting = asyncio.create_task(rig.agents.start("Task"))
    await settle()
    [record] = rig.agents.snapshot()
    assert record.status == "starting"
    sending = asyncio.create_task(rig.agents.message(record.agent_id, "also Y"))
    await settle()
    assert not sending.done()
    opening.set()
    await starting
    await sending
    session = rig.gateway.sessions[0]
    assert session.prompts == ["Begin the task in your brief.", "[Alex] also Y"]
    session.release()
    await until(lambda: record.status == "idle")
    assert record.report == "two"


async def test_a_message_to_an_idle_agent_reopens_its_session_with_the_sender(rig: Rig):
    rig.gateway.script(query("one"))
    rig.gateway.script(query("two"))
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    await rig.agents.message(record.agent_id, "hurry", sender="jarvis")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    assert rig.gateway.sessions[1].prompts == ["[Jarvis] hurry"]
    await until(lambda: record.report == "two" and record.status == "idle")
    assert rig.gateway.sessions[1].closed


async def test_an_interrupt_cuts_the_query_and_the_agent_idles_closed_without_a_report(rig: Rig):
    found = events(rig, AgentFinished)
    rig.gateway.script([AssistantText(text="working"), HOLD])
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "running")
    await settle()
    await rig.agents.interrupt(record.agent_id)
    await until(lambda: record.status == "idle")
    assert record.report is None and not found
    assert rig.gateway.sessions[0].closed


async def test_stop_closes_the_process_and_resume_reopens_the_session_id(rig: Rig):
    rig.gateway.script([AssistantText(text="working"), HOLD])
    rig.gateway.script(query("two"))
    record = await rig.agents.start("Task")
    record.session_id = SESSION_ID
    await rig.agents.stop(record.agent_id)
    assert record.status == "stopped" and rig.gateway.sessions[0].closed
    assert record.ended_ts is not None
    await rig.agents.message(record.agent_id, "continue", sender="owner")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    assert rig.gateway.sessions[1].prompts == ["[Alex] continue"]
    await until(lambda: record.status == "idle" and record.report == "two")


async def test_agents_hold_no_resume_method(rig: Rig):
    assert not hasattr(rig.agents, "resume")


async def test_delete_stops_the_agent_and_drops_it(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    await rig.agents.delete(record.agent_id)
    assert rig.gateway.sessions[0].closed
    assert rig.agents.snapshot() == []
    rig.make()
    assert rig.agents.snapshot() == []


async def test_delete_removes_the_agents_session_transcript_and_stop_keeps_it(rig: Rig):
    from claude_agent_sdk._internal.sessions import _canonicalize_path, _get_project_dir

    folder = _get_project_dir(_canonicalize_path(str(rig.paths.wiki_dir)))
    folder.mkdir(parents=True)
    path = folder / f"{SESSION_ID}.jsonl"
    path.write_text("{}\n")
    rig.gateway.script(query("ok"), [HOLD])
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    assert record.session_id == SESSION_ID
    await rig.agents.stop(record.agent_id)
    assert path.exists()
    await rig.agents.delete(record.agent_id)
    assert not path.exists()


async def test_a_stream_that_ends_fails_the_agent(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    await settle()
    rig.gateway.sessions[0].end_stream()
    await until(lambda: record.status == "failed")
    assert record.error == "The Claude process ended"
    assert rig.gateway.sessions[0].closed


async def test_a_stream_error_fails_the_agent_with_its_reason(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    await settle()
    rig.gateway.sessions[0].fail_stream(RuntimeError("limit"))
    await until(lambda: record.status == "failed")
    assert record.error == "limit"


async def test_a_session_that_does_not_open_leaves_a_failed_record(rig: Rig):
    record = await rig.agents.start("Task")
    assert record.status == "failed" and "did not open" in (record.error or "")


async def test_the_cap_counts_starting_and_running_agents(tmp_path):
    small = Rig(tmp_path / "two", max_running=1)
    small.gateway.script([HOLD, *query("one")])
    first = await small.agents.start("One")
    with pytest.raises(ValueError, match="1 of 1 agents run"):
        await small.agents.start("Two")
    small.gateway.sessions[0].release()
    await until(lambda: first.status == "idle")
    small.gateway.script(query("ok"))
    await small.agents.start("Two")


async def test_names_are_unique_and_derived_from_the_task(tmp_path):
    rig = Rig(tmp_path, max_running=3)
    rig.gateway.script([HOLD])
    rig.gateway.script([HOLD])
    first = await rig.agents.start("Research the tea market")
    second = await rig.agents.start("Research the tea market")
    assert (first.name, second.name) == ("research-the-tea-market", "research-the-tea-market-2")
    with pytest.raises(ValueError, match="already named"):
        await rig.agents.start("Other", name="Research-the-tea-market")


async def test_an_agent_is_named_by_id_prefix_or_name(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task", name="Tea")
    assert rig.agents.resolve("tea") == record.agent_id
    assert rig.agents.resolve(record.agent_id[:8]) == record.agent_id
    with pytest.raises(ValueError, match="names 0 agents"):
        rig.agents.resolve("coffee")


async def test_an_agent_is_named_by_its_heading(rig: Rig):
    rig.gateway.script([HOLD], [HOLD])
    record = await rig.agents.start("Task", name="tea", title="Tea prices in Munich")
    await rig.agents.start("Other", name="other", title="Coffee")
    assert rig.agents.resolve("tea prices in munich") == record.agent_id


async def test_a_heading_shared_by_two_agents_is_ambiguous(rig: Rig):
    rig.gateway.script([HOLD], [HOLD])
    await rig.agents.start("One", name="one", title="Same title")
    await rig.agents.start("Two", name="two", title="Same title")
    with pytest.raises(ValueError, match="names 2 agents"):
        rig.agents.resolve("Same title")


async def test_a_non_blocking_escalate_returns_the_default_at_once(rig: Rig):
    found = events(rig, AgentAsked)
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    reply = await rig.agents.ask(record.agent_id, "Which format?", False, "pdf")
    assert reply == "Noted; continue on your default: pdf"
    [asked] = found
    assert asked.question.question == "Which format?" and asked.name == record.name
    assert record.questions[0].answer is None


END_TURN = "Asked. End your turn now; the answer reaches you as a message."


async def ask(rig: Rig, record, question: str = "Delete it?"):
    """The agent's blocking `escalate` call; returns the reply and the recorded question."""
    reply = await rig.agents.ask(record.agent_id, question, True, "keep")
    return reply, record.questions[-1]


async def test_a_turn_that_ends_on_a_blocking_question_tells_the_question_alone(rig: Rig):
    found = events(rig, AgentFinished, AgentAsked, Notice)
    rig.gateway.script([HOLD, *query("I end my turn.")])
    rig.gateway.script(query("The draft stays."))
    record = await rig.agents.start("Task")
    await settle()
    reply, question = await ask(rig, record)
    assert reply == END_TURN
    rig.gateway.sessions[0].release()
    await until(lambda: record.status == "idle")
    assert record.report is None
    assert [type(e) for e in found] == [AgentAsked, Notice]
    await rig.agents.answer(record.agent_id, question.question_id, "keep it")
    assert rig.gateway.sessions[1].prompts == [
        "[Jarvis] Answer to your question 'Delete it?': keep it"
    ]
    await until(lambda: record.report == "The draft stays.")
    assert question.answer == "keep it"


async def test_an_answer_taken_into_the_asking_turn_leaves_its_report(rig: Rig):
    rig.gateway.script([HOLD, *query("Done as answered.")], FOLD)
    record = await rig.agents.start("Task")
    await settle()
    _, question = await ask(rig, record)
    await rig.agents.answer(record.agent_id, question.question_id, "yes")
    rig.gateway.sessions[0].release()
    await until(lambda: record.status == "idle")
    assert record.report == "Done as answered."


async def test_an_answer_queued_behind_the_asking_turn_yields_one_report(rig: Rig):
    found = events(rig, AgentFinished)
    rig.gateway.script([HOLD, *query("I end my turn.")], query("Done."))
    record = await rig.agents.start("Task")
    await settle()
    _, question = await ask(rig, record)
    await rig.agents.answer(record.agent_id, question.question_id, "yes")
    rig.gateway.sessions[0].release()
    await until(lambda: record.status == "idle")
    assert [e.report for e in found] == ["Done."]


@pytest.mark.parametrize("ending", ["stopped", "failed"])
async def test_the_question_of_a_stopped_or_failed_agent_stays_open_and_wakes_it(rig: Rig, ending):
    rig.gateway.script([AssistantText(text="working"), HOLD])
    rig.gateway.script(query("two"))
    record = await rig.agents.start("Task")
    record.session_id = SESSION_ID
    await settle()
    _, question = await ask(rig, record)
    if ending == "stopped":
        await rig.agents.stop(record.agent_id)
    else:
        rig.gateway.sessions[0].end_stream()
    await until(lambda: record.status == ending)
    assert question.answer is None
    await rig.agents.answer(record.agent_id, question.question_id, "yes")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    await until(lambda: record.report == "two")


async def test_an_answer_an_agent_without_a_session_cannot_take_leaves_the_question(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    _, question = await ask(rig, record)
    await rig.agents.stop(record.agent_id)
    with pytest.raises(ValueError, match="holds no session"):
        await rig.agents.answer(record.agent_id, question.question_id, "yes")
    assert question.answer is None and question.answered_ts is None


async def test_an_answer_nobody_waits_for_reaches_the_agent_as_a_message(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    await rig.agents.ask(record.agent_id, "Which format?", False, "pdf")
    await rig.agents.answer(record.agent_id, record.questions[0].question_id, "docx")
    prompts = rig.gateway.sessions[0].prompts
    assert prompts[1] == "[Jarvis] Answer to your question 'Which format?': docx"


async def test_an_answer_to_a_stopped_agent_resumes_it(rig: Rig):
    rig.gateway.script(query("one"))
    rig.gateway.script(query("two"))
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    await rig.agents.ask(record.agent_id, "Which?", False, "a")
    await rig.agents.stop(record.agent_id)
    await rig.agents.answer(record.agent_id, record.questions[0].question_id, "b")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    await until(lambda: record.report == "two")


async def test_an_answered_question_is_refused_a_second_time(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    await rig.agents.ask(record.agent_id, "Which?", False, "a")
    question_id = record.questions[0].question_id
    await rig.agents.answer(record.agent_id, question_id, "b")
    with pytest.raises(ValueError, match="no open question"):
        await rig.agents.answer(record.agent_id, question_id, "c")


async def test_records_survive_a_reload_with_reports_and_questions(rig: Rig):
    rig.gateway.script(query("The report."))
    record = await rig.agents.start("Task", name="tea")
    await until(lambda: record.status == "idle")
    await rig.agents.ask(record.agent_id, "Which?", False, "a")
    await rig.agents.close()
    rig.make()
    [loaded] = rig.agents.snapshot()
    assert loaded.name == "tea" and loaded.status == "idle"
    assert loaded.report == "The report."
    assert [q.question for q in loaded.questions if q.answer is None] == ["Which?"]
    assert loaded.session_id == SESSION_ID
    assert loaded.ended_ts is not None


async def test_a_live_agent_comes_back_stopped_after_a_reload(rig: Rig):
    rig.gateway.script([AssistantText(text="working"), HOLD])
    await rig.agents.start("Task", name="tea")
    await rig.agents.close()
    rig.make()
    [loaded] = rig.agents.snapshot()
    assert loaded.status == "stopped" and loaded.ended_ts is not None


async def test_close_stops_every_process_and_keeps_open_questions(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    _, question = await ask(rig, record)
    await rig.agents.close()
    assert rig.gateway.sessions[0].closed
    assert question.answer is None


async def test_snapshot_lists_every_agent_not_deleted_newest_first(rig: Rig):
    rig.gateway.script([HOLD])
    live = await rig.agents.start("Live")
    rig.gateway.script(query("one"))
    old = await rig.agents.start("Old")
    await until(lambda: old.status == "idle")
    await rig.agents.stop(old.agent_id)
    live.started_ts, old.started_ts = 1.0, 2.0
    rig.conversation = "C2"
    assert [r.name for r in rig.agents.snapshot()] == [old.name, live.name]
    await rig.agents.delete(old.agent_id)
    assert [r.name for r in rig.agents.snapshot()] == [live.name]


async def test_output_events_carry_each_entry(rig: Rig):
    found = events(rig, AgentOutput)
    rig.gateway.script(query("hi"))
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    assert [e.entry.text for e in found] == ["hi"]


async def test_a_question_open_across_a_reload_is_answered_by_resuming_the_agent(rig: Rig):
    rig.gateway.script(query("one"))
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    await ask(rig, record)
    await rig.agents.close()
    rig.make()
    [loaded] = rig.agents.snapshot()
    rig.gateway.script(query("two"))
    await rig.agents.answer(loaded.agent_id, loaded.questions[0].question_id, "b")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    await until(lambda: loaded.report == "two")


async def test_two_messages_to_a_waking_agent_arrive_in_order(rig: Rig, monkeypatch):
    rig.gateway.script(query("one"))
    rig.gateway.script([HOLD, *query("two")], query("three"))
    record = await rig.agents.start("Task")
    await until(lambda: record.status == "idle")
    reading = asyncio.Event()

    async def slow_entries(self, session_id, ts):
        await reading.wait()
        return []

    monkeypatch.setattr("jarvis.agents.agent_history.AgentHistory.entries", slow_entries)
    first = asyncio.create_task(rig.agents.message(record.agent_id, "first"))
    second = asyncio.create_task(rig.agents.message(record.agent_id, "second"))
    await settle()
    reading.set()
    await asyncio.gather(first, second)
    assert rig.gateway.sessions[1].prompts == ["[Alex] first", "[Alex] second"]


async def test_cores_take_the_lowest_free_number_and_delete_frees_it(rig: Rig):
    found = events(rig, AgentChanged)
    rig.gateway.script([HOLD], [HOLD], [HOLD], [HOLD])
    one = await rig.agents.start("One", name="one")
    two = await rig.agents.start("Two", name="two")
    three = await rig.agents.start("Three", name="three")
    assert [one.core, two.core, three.core] == [1, 2, 3]
    await rig.agents.delete(two.agent_id)
    four = await rig.agents.start("Four", name="four")
    assert four.core == 2 and one.core == 1 and three.core == 3
    assert {(e.agent_id, e.core) for e in found} >= {(two.agent_id, 2), (four.agent_id, 2)}
    assert four.label == "Core 2"


async def test_an_agent_is_named_by_its_core(rig: Rig):
    rig.gateway.script([HOLD], [HOLD])
    one = await rig.agents.start("One", name="one")
    two = await rig.agents.start("Two", name="two")
    assert rig.agents.resolve("Core 2") == two.agent_id
    assert rig.agents.resolve("core 1") == one.agent_id
    assert rig.agents.resolve("2") == two.agent_id
    with pytest.raises(ValueError, match="names 0 agents"):
        rig.agents.resolve("Core 9")


async def test_cores_persist_across_a_reload_and_stored_records_without_one_are_recent(rig: Rig):
    rig.gateway.script([HOLD])
    rig.gateway.script(query("done"))
    held = await rig.agents.start("Held", name="held")
    done = await rig.agents.start("Done", name="done")
    await until(lambda: done.status == "idle")
    await rig.agents.close()
    store = rig.paths.data_dir / "agents" / "agents.json"
    stored = json.loads(store.read_text())
    stored.append(
        {
            "agent_id": "c" * 32,
            "name": "old",
            "task": "T",
            "model": "opus",
            "effort": "medium",
            "status": "idle",
            "started_ts": 1.0,
        }
    )
    store.write_text(json.dumps(stored))
    rig.make()
    cores = {r.name: r.core for r in rig.agents.snapshot()}
    assert cores == {"held": held.core, "done": done.core, "old": None}
    assert rig.agents.record("c" * 32).label == "Old"


async def test_a_finished_agent_keeps_its_core_for_keep_s_then_moves_to_recent(rig: Rig):
    found = events(rig, AgentChanged)
    rig.gateway.script(query("done"))
    record = await rig.agents.start("Done", name="done")
    await until(lambda: record.status == "idle")
    assert record.core == 1 and rig.agents.snapshot()[0].core == 1
    record.ended_ts -= rig.config.keep_s - 5
    assert rig.agents.snapshot()[0].core == 1
    record.ended_ts -= 10
    assert rig.agents.snapshot()[0].core is None
    assert [(e.status, e.core) for e in found][-1] == ("idle", None)
    rig.gateway.script([HOLD])
    other = await rig.agents.start("Other", name="other")
    assert other.core == 1


async def test_a_start_with_every_core_held_takes_the_core_of_the_longest_idle_agent(tmp_path):
    rig = Rig(tmp_path, max_running=2)
    rig.gateway.script(query("a"))
    rig.gateway.script(query("b"))
    rig.gateway.script([HOLD])
    first = await rig.agents.start("First", name="first")
    second = await rig.agents.start("Second", name="second")
    await until(lambda: first.status == "idle" and second.status == "idle")
    first.ended_ts, second.ended_ts = 100.0 + time.time(), 50.0 + time.time()
    third = await rig.agents.start("Third", name="third")
    assert (first.core, second.core, third.core) == (1, None, 2)


async def test_every_core_running_refuses_a_start_a_message_and_an_answer(tmp_path):
    rig = Rig(tmp_path, max_running=1)
    rig.gateway.script(query("a"))
    rig.gateway.script([HOLD, *query("b")])
    first = await rig.agents.start("First", name="first")
    await until(lambda: first.status == "idle")
    _, question = await ask(rig, first)
    await rig.agents.start("Second", name="second")
    full = "1 of 1 agents run; wait or stop one"
    with pytest.raises(ValueError, match=full):
        await rig.agents.start("Third")
    with pytest.raises(ValueError, match=full):
        await rig.agents.message(first.agent_id, "go")
    with pytest.raises(ValueError, match=full):
        await rig.agents.answer(first.agent_id, question.question_id, "yes")
    assert question.answer is None and first.status == "idle" and len(rig.gateway.opens) == 2
    rig.gateway.sessions[1].release()


async def test_a_message_gives_a_recent_agent_the_lowest_free_core(rig: Rig):
    rig.gateway.script(query("one"))
    rig.gateway.script([HOLD])
    rig.gateway.script(query("again"))
    one = await rig.agents.start("One", name="one")
    await until(lambda: one.status == "idle")
    two = await rig.agents.start("Two", name="two")
    one.core = None
    assert (two.core, one.label) == (2, "One")
    await rig.agents.message(one.agent_id, "again")
    assert one.core == 1 and one.label == "Core 1"
    await until(lambda: one.report == "again")
