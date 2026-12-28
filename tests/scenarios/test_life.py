"""Reload, restart, a failed start, and what stays off the record."""

import pytest

from tests.rig.steps import lose, say, silent, use, write

RELOAD_CODE = 3


def mind(query):
    text = query.prompt
    if "reload now" in text:
        yield use("reload")
        yield say("Reloading.")
    elif "stop listening" in text:
        yield use("mute")
        yield say("Muted.")
    elif "off the record" in text:
        yield use("off_record", on=True)
        yield say("Off the record.")
    elif "[Person" in text or "[Typed]" in text:
        yield say("Understood.")
    else:
        yield silent()


def heard_by_the_memory_pass(rig, since: int) -> str:
    """The prompts of the one-shot sessions asked after `since` queries."""
    return "\n".join(q.text for q in rig.claude.queries[since:] if q.kind == "pass")


async def test_a_reload_keeps_the_conversation_and_typed_mode(rig):
    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("remember the number seven.")
        await j.until(lambda: "Understood." in j.heard)
        await j.quiet()
        j.type("reload now")
        await j.until(j.app.done)
    assert j.code == RELOAD_CODE
    async with rig.run() as j:
        await j.until(lambda: "Understood." in j.screen)
        assert not j.heard, "a typed conversation stays written after the reload"
        records = j.records()
        assert len({record["conversation_id"] for record in records}) == 1
        assert "remember the number seven." in rig.claude.asked()[-1].holds() + j.screen


async def test_a_reload_keeps_the_microphone_muted(rig):
    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("stop listening please.")
        await j.until(lambda: "Muted." in j.heard)
        await j.quiet()
        j.type("reload now")
        await j.until(j.app.done)
    async with rig.run() as j:
        await j.until(lambda: "Muted." in j.screen)
        before = len(rig.claude.asked())
        j.say("do you hear this?")
        await j.silence(0.6)
        assert len(rig.claude.asked()) == before


async def test_a_restart_keeps_the_record_and_opens_a_new_conversation(rig):
    rig.claude.mind = mind
    async with rig.run("text") as j:
        j.type("one for the record")
        await j.turns_reach(2)
    async with rig.run("text") as j:
        j.type("two for the record")
        await j.turns_reach(4)
        first, second = j.records()[0], j.records()[2]
        assert first["text"] == "one for the record"
        assert first["conversation_id"] != second["conversation_id"]
        assert "one for the record" not in "".join(rig.claude.asked("two for")[-1].users())


@pytest.mark.parametrize("failing", ["speech", "microphone"])
async def test_a_failed_start_closes_what_it_opened(rig, failing):
    run = rig.run()
    if failing == "speech":
        rig.faults["speech"] = RuntimeError("no speech weights")
    else:

        def microphone(**_):
            raise RuntimeError("no microphone")

        run.room.microphone = microphone
    with pytest.raises((AssertionError, RuntimeError)):
        async with run:
            await run.until(run.app.done)
    assert run.app.done()
    assert isinstance(run.app.exception(), RuntimeError)
    assert [stream.name for stream in run.room.streams if stream.open] == []
    assert [client.kind for client in rig.claude.clients if client.connected] == []


async def test_words_off_the_record_stay_out_of_the_memory_pass(rig):
    rig.set(memory_file={"enabled": True})
    rig.claude.mind = mind
    async with rig.run("text") as j:
        j.type("my street is Elm")
        await j.turns_reach(2)
        j.type("off the record")
        await j.turns_reach(4)
        j.type("the code word is mango")
        await j.turns_reach(6)
        since = len(rig.claude.queries)
    remembered = heard_by_the_memory_pass(rig, since)
    assert "Elm" in remembered
    assert "mango" not in remembered


async def test_off_the_record_holds_across_a_reload(rig):
    rig.set(memory_file={"enabled": True})
    rig.claude.mind = mind
    async with rig.run("text") as j:
        j.type("my street is Elm")
        await j.turns_reach(2)
        j.type("off the record")
        await j.turns_reach(4)
        j.type("reload now")
        await j.until(j.app.done)
    async with rig.run("text") as j:
        await j.until(lambda: "Understood." in j.screen)
        j.type("the code word is papaya")
        await j.until(lambda: any("papaya" in text for _, text in j.turns()))
        await j.until(
            lambda: rig.claude.asked("papaya") and j.records()[-1]["speaker"] == "assistant"
        )
        since = len(rig.claude.queries)
    remembered = heard_by_the_memory_pass(rig, since)
    assert "Elm" in remembered
    assert "papaya" not in remembered


async def test_a_tool_summary_off_the_record_stays_out_of_the_memory_pass(rig):
    rig.set(memory_file={"enabled": True})
    rig.claude.mind = lambda query: (
        [use("lexicon_correct", heard="sonar", meant="Zonar"), say("Noted.")]
        if "spelled" in query.prompt
        else mind(query)
    )
    rig.claude.passes = lambda query: [
        write("SUMMARY " + query.prompt if "[Action]" in query.prompt else "NOTHING NEW")
    ]
    async with rig.run("text") as j:
        j.type("my street is Elm")
        await j.turns_reach(2)
        j.type("off the record")
        await j.turns_reach(4)
        j.type("it is spelled Zonar")
        await j.turns_reach(6)
        since = len(rig.claude.queries)
    remembered = heard_by_the_memory_pass(rig, since)
    assert "Elm" in remembered
    assert "Zonar" not in remembered


def trouble(rig, text: str) -> bool:
    """Whether `text` holds one of the lines Jarvis says when Claude is out of reach."""
    return any(line.split(",")[0] in text for line in rig.config.responder.connection_line)


@pytest.mark.parametrize("when", ["before", "during"])
async def test_a_lost_connection_is_said_and_the_next_line_is_answered(rig, when):
    rig.claude.mind = lambda query: [lose()] if "first" in query.prompt else mind(query)
    async with rig.run() as j:
        rig.claude.unreachable = when == "before"
        j.say("the first question.")
        await j.until(lambda: trouble(rig, j.heard))
        rig.claude.unreachable = False
        await j.quiet()
        j.say("the second question.", after=0.3)
        await j.until(lambda: "Understood." in j.heard)
