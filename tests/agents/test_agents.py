import asyncio
import json
import time

import pytest

from jarvis.agents.agent_opener import SESSION_TOOLS
from jarvis.config.agents_config import AgentsConfig
from jarvis.contracts import AgentAsked, AgentChanged, AgentFinished, AgentOutput, AgentStopped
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


async def test_the_session_opens_with_the_agent_role_the_fence_and_no_send_tool(rig: Rig):
    rig.gateway.script(query("ok"))
    record = await rig.agents.start("Research tea")
    await until(lambda: record.status == "idle")
    [opened] = rig.gateway.opens
    assert (opened["role"], opened["effort"], opened["model"]) == ("agent", "medium", "sonnet")
    assert opened["mcp_tools"] == ["calendar_events", "mail_read", "escalate"]
    assert opened["tools"] == SESSION_TOOLS
    assert {"mail_send", "safari_click", "whatsapp_send"} <= set(opened["fenced_tools"])
    assert opened["resume"] is None
    assert opened["cwd"] == rig.paths.data_dir / "run" / "agents"
    assert (
        opened["read_roots"]
        == opened["add_dirs"]
        == [
            rig.paths.wiki_dir,
            rig.paths.workspace_dir,
        ]
    )


async def test_an_agent_session_receives_the_write_roots_of_agents(rig: Rig):
    rig.gateway.script(query("ok"))
    record = await rig.agents.start("Read only")
    await until(lambda: record.status == "idle")
    [opened] = rig.gateway.opens
    assert opened["write_roots"] == [] and opened["writes"] is False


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
    real_open = FakeAgentGateway.open

    async def slow_open(self, *args, **kwargs):
        await opening.wait()
        return await real_open(self, *args, **kwargs)

    rig.gateway.script([HOLD, *query("one")], query("two"))
    rig.gateway.open = slow_open.__get__(rig.gateway)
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


async def test_a_blocking_escalate_waits_for_the_answer(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    waiting = asyncio.create_task(rig.agents.ask(record.agent_id, "Delete it?", True, "keep"))
    await settle()
    assert not waiting.done()
    question = record.questions[0]
    await rig.agents.answer(record.agent_id, question.question_id, "yes")
    assert await waiting == "Answer: yes"
    assert question.answer == "yes"
    assert rig.gateway.sessions[0].prompts == ["Begin the task in your brief."]


async def test_a_blocking_escalate_past_the_tool_timeout_replies_and_the_answer_is_a_message(
    rig: Rig,
):
    rig.tool_timeout_s = 0.05
    rig.make()
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    reply = await rig.agents.ask(record.agent_id, "Delete it?", True, "keep")
    assert reply == "Denis has yet to answer; his answer reaches you as a message."
    await rig.agents.answer(record.agent_id, record.questions[0].question_id, "yes")
    prompts = rig.gateway.sessions[0].prompts
    assert prompts[1] == "[Jarvis] Answer to your question 'Delete it?': yes"


async def test_stop_resolves_a_waiting_question(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    waiting = asyncio.create_task(rig.agents.ask(record.agent_id, "Delete it?", True, "keep"))
    await settle()
    await rig.agents.stop(record.agent_id)
    assert await waiting == "The task was stopped"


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


async def test_unsettled_returns_the_stored_report_and_open_questions_of_recent_agents(rig: Rig):
    rig.gateway.script(query("The report."))
    record = await rig.agents.start("Task", name="tea")
    await until(lambda: record.status == "idle")
    await rig.agents.ask(record.agent_id, "Which?", False, "a")
    await rig.agents.close()
    rig.make()
    events = rig.agents.unsettled(0.0)
    assert [type(e).__name__ for e in events] == ["AgentFinished", "AgentAsked"]
    assert events[0].report == "The report." and events[1].question.question == "Which?"
    assert rig.agents.unsettled(record.ended_ts + 1) == []


async def test_a_live_agent_comes_back_stopped_after_a_reload(rig: Rig):
    rig.gateway.script([AssistantText(text="working"), HOLD])
    await rig.agents.start("Task", name="tea")
    await rig.agents.close()
    rig.make()
    [loaded] = rig.agents.snapshot()
    assert loaded.status == "stopped" and loaded.ended_ts is not None


async def test_unsettled_names_each_agent_the_load_stopped_mid_work(rig: Rig):
    rig.gateway.script([HOLD])
    rig.gateway.script(query("done"))
    working = await rig.agents.start("Task", name="tea")
    finished = await rig.agents.start("Other", name="coffee")
    await until(lambda: finished.status == "idle")
    await rig.agents.close()
    rig.make()
    stopped = [e for e in rig.agents.unsettled(0.0) if isinstance(e, AgentStopped)]
    assert [(e.agent_id, e.name, e.task) for e in stopped] == [(working.agent_id, "tea", "Task")]
    assert stopped[0].stopped_ts == rig.agents.record(working.agent_id).ended_ts
    rig.make()
    assert not [e for e in rig.agents.unsettled(0.0) if isinstance(e, AgentStopped)]


async def test_close_stops_every_process_and_resolves_waiting_questions(rig: Rig):
    rig.gateway.script([HOLD])
    record = await rig.agents.start("Task")
    waiting = asyncio.create_task(rig.agents.ask(record.agent_id, "Which?", True, "a"))
    await settle()
    await rig.agents.close()
    assert rig.gateway.sessions[0].closed
    assert await waiting == "The task was stopped"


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
    waiting = asyncio.create_task(rig.agents.ask(record.agent_id, "Which?", True, "a"))
    await settle()
    await rig.agents.close()
    assert await waiting == "The task was stopped"
    rig.make()
    [loaded] = rig.agents.snapshot()
    rig.gateway.script(query("two"))
    await rig.agents.answer(loaded.agent_id, loaded.questions[0].question_id, "b")
    assert rig.gateway.opens[1]["resume"] == SESSION_ID
    await until(lambda: loaded.report == "two")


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


async def test_every_core_running_refuses_the_start_and_a_message_to_a_recent_agent_waits(
    tmp_path,
):
    rig = Rig(tmp_path, max_running=1)
    rig.gateway.script(query("a"))
    rig.gateway.script([HOLD, *query("b")])
    rig.gateway.script(query("woken"))
    rig.gateway.script(query("woken"))
    first = await rig.agents.start("First", name="first")
    await until(lambda: first.status == "idle")
    first.core = None
    second = await rig.agents.start("Second", name="second")
    assert second.core == 1
    with pytest.raises(ValueError, match="1 of 1 agents run"):
        await rig.agents.start("Third")
    await rig.agents.message(first.agent_id, "go")
    assert first.waiting and first.core is None and first.status == "idle"
    await rig.agents.message(first.agent_id, "and this")
    assert len(rig.gateway.opens) == 2
    rig.gateway.sessions[1].release()
    await until(lambda: first.report == "woken")
    assert not first.waiting and first.core == 1
    assert rig.gateway.sessions[2].prompts[0] == "[Alex] go"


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
