"""Interpretations of how they work together: asked for, written at night, or switched off."""

import asyncio
from pathlib import Path

from jarvis.config.interpretation_config import InterpretationConfig
from tests.rig.permission import described
from tests.rig.steps import say, silent, use, wait, write

SUMMARY = "Only mail from people matters."
ASKED = "think about how we work together."
INTERPRETATION_TOOLS = {
    "start_interpretation_run",
    "stop_interpretation_run",
    "interpretation_progress",
    "show_interpretation",
    "close_interpretation",
}


def switch_on(rig):
    values = rig.config.experimental.interpretation.model_dump() | {"enabled": True}
    rig.set(experimental={"interpretation": InterpretationConfig.model_validate(values)})


def thinking(gate: asyncio.Event):
    """The one-question sessions: a finder held by `gate` that hands on one subject."""

    def answer(query):
        if "# The subject" in query.prompt:
            yield use(
                "save_interpretation",
                title="Your mail",
                summary=SUMMARY,
                waits_for_owner=True,
                text="You want less of it.",
            )
            yield write("Done.")
        elif "# The last run" in query.prompt:
            yield wait(gate)
            yield use("interpret_subject", name="mail", subject="Mail.", where_to_look="Monday.")
            yield write("Done.")
        else:
            yield write("NOTHING NEW")

    return answer


def mind(on_news):
    def answer(query):
        if "[Status]" in query.prompt and "Person" not in query.prompt:
            yield on_news
        elif "think about" in query.prompt:
            yield use("start_interpretation_run")
            yield say("I will.")
        elif "open it" in query.prompt:
            yield use("show_interpretation", name="mail")
            yield say("There.")
        elif "Person" in query.prompt:
            yield say("Yes.")
        else:
            yield silent()

    return answer


def told(rig) -> list:
    """The queries whose message carried the interpretation's summary to System 1."""
    return [query for query in rig.claude.asked() if SUMMARY in query.prompt]


async def test_a_run_he_asks_for_goes_on_beside_the_talk_and_ends_with_its_news(rig):
    switch_on(rig)
    rig.set(reflex={"enabled": True})
    gate = asyncio.Event()
    rig.claude.passes = thinking(gate)
    rig.claude.mind = mind(say("I have something on your mail."))
    rig.mac.rule("open", "")
    async with rig.run() as j:
        j.say(ASKED)
        await j.until(lambda: "I will." in j.heard)
        await j.quiet()
        j.say("and what is the time?", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()
        judged = list(rig.reflexed)
        assert judged, "his spoken words reach the reflex"

        gate.set()
        await j.until(lambda: "something on your mail." in j.heard)
        await j.quiet()
        assert rig.reflexed == judged, "a turn the news starts leaves the reflex alone"

        j.say("open it.", after=0.3)
        await j.until(lambda: "There." in j.heard)
        assert len(told(rig)) == 1
        [command] = [call for call in rig.mac.calls if call[0] == "open"]
        assert Path(command[1]).parts[-3:] == ("interpretations", "open", "mail.md")


async def test_news_of_a_run_rides_with_his_words_when_he_speaks_first(rig):
    switch_on(rig)
    gate = asyncio.Event()
    rig.claude.passes = thinking(gate)
    rig.claude.mind = mind(say("Unasked."))
    async with rig.run() as j:
        j.say(ASKED)
        await j.until(lambda: "I will." in j.heard)
        await j.quiet()
        j.say("here is a rather long thought of mine about the weather and the lunch we had")
        half = len(j.room.pending) // 2
        await j.until(lambda: len(j.room.pending) < half)
        gate.set()
        await j.until(lambda: "Yes." in j.heard)
        await j.quiet()

        assert "lunch" in told(rig)[0].prompt
        assert "Unasked." not in j.heard


async def test_a_night_run_an_hour_into_the_quiet_is_kept_for_his_next_words(rig):
    switch_on(rig)
    gate = asyncio.Event()
    rig.claude.passes = thinking(gate)
    rig.claude.mind = mind(silent())
    rig.clock.set(21, 30)
    async with rig.run() as j:
        rig.clock.set(22, 0)
        await j.until(lambda: any(q.kind == "pass" for q in rig.claude.queries))
        rig.clock.set(22, 30)
        gate.set()
        await j.until(lambda: told(rig))
        await j.silence(0.5)

        [news] = told(rig)
        assert "of the night" in news.prompt and "22:30" in news.prompt
        assert j.heard == ""

        j.say("good morning.")
        await j.until(lambda: "Yes." in j.heard)
        assert SUMMARY in "\n".join(rig.claude.asked("good morning")[-1].users())
        assert len(told(rig)) == 1


async def test_quitting_during_a_run_ends_it_cleanly(rig):
    switch_on(rig)
    rig.claude.passes = thinking(asyncio.Event())
    rig.claude.mind = mind(silent())
    async with rig.run() as j:
        j.say(ASKED)
        await j.until(lambda: "I will." in j.heard)
        await j.until(lambda: any(q.kind == "pass" for q in rig.claude.queries))
        await j.quiet()

    assert j.code == 0
    assert not any(client.connected for client in rig.claude.clients)


async def trace(rig) -> tuple:
    """What one start shows of Jarvis: System 1's tools, its prompt and the named tasks."""
    async with rig.run("text") as j:
        await j.until(lambda: any(task.get_name() == "health" for task in asyncio.all_tasks()))
        j.type("hello.")
        await j.until(lambda: rig.claude.asked())
        options = rig.claude.session("system1")
        prompt = options.system_prompt
        path = prompt["path"] if isinstance(prompt, dict) else prompt
        tasks = {task.get_name() for task in asyncio.all_tasks()}
        tools = described(options)
    named = {name for name in tasks if not name.startswith("Task-")}
    return tools, Path(path).read_text(encoding="utf-8"), named


async def test_switched_off_interpretations_on_disk_leave_no_trace(rig):
    rig.claude.mind = mind(silent())
    without = await trace(rig)

    interpretations = rig.config.paths.data_dir / "memory" / "interpretations" / "open"
    interpretations.mkdir(parents=True)
    (interpretations / "mail.md").write_text(
        "Your mail\n\n## Summary\nLess of it.\n\n## Interpretation\nLess.\n"
    )
    with_interpretations = await trace(rig)

    tools, prompt, tasks = with_interpretations
    assert with_interpretations == without
    assert not INTERPRETATION_TOOLS & set(tools) and "interpretation" not in tasks
    assert "Less of it." not in prompt
    assert "interpretation" not in tools["recall_thread"]

    switch_on(rig)
    tools, prompt, tasks = await trace(rig)
    assert INTERPRETATION_TOOLS <= set(tools) and "interpretation" in tasks
    assert "Less of it." in prompt and "interpretation" in tools["recall_thread"]
