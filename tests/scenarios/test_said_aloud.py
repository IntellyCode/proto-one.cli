"""System 1 reads `[Said aloud]` only for what its session cannot know he heard."""

import asyncio
from pathlib import Path

import pytest

from tests.rig.mouth import Mouth
from tests.rig.steps import say, use, wait
from tests.scenarios.test_carried_lines import (
    greeted,
    handing_over,
    lunch_during_the_summary,
    mind,
)

LINE = "[Said aloud]"
UNHEARD = f"{LINE}: (nothing)"
TIDE = "The tide turns at noon."
STORY = "Once upon a time " + " ".join(f"step{i}" for i in range(40)) + "."


def known(query) -> str:
    """All that System 1 has, each part once: its system prompt, transcript and turn context."""
    prompt = Path(query.client.options.system_prompt["path"]).read_text()
    return "\n".join([prompt, *query.users(), query.context])


def teller(*after):
    """Tells the story for "story", takes `after` steps, and answers everything else."""

    def answer(query):
        if "story" in query.prompt.rsplit("]: ", 1)[-1]:
            yield say(STORY)
            for step in after:  # noqa: UP028 - a tuple takes no send()
                yield step
        elif "next" in query.prompt.rsplit("]: ", 1)[-1]:
            yield say("Yes.")
        else:
            yield say(TIDE)

    return answer


def replies(j) -> list[dict]:
    """The stored assistant turns."""
    return [row for row in j.records() if row["speaker"] == "assistant"]


async def next_query(j, mode: str = "voice"):
    """Asks "what comes next?" and returns the query once it is answered."""
    if mode == "voice":
        j.say("what comes next?", after=0.3)
        await j.until(lambda: "Yes." in j.heard)
    else:
        j.type("what comes next?")
        await j.until(lambda: "Yes." in j.screen)
    return j.claude.asked("next")[-1]


@pytest.mark.parametrize("mode", ["voice", "text"])
async def test_a_reply_that_played_whole_is_left_to_the_session(rig, mode):
    rig.claude.mind = teller()
    async with rig.run(mode) as j:
        if mode == "voice":
            j.say("when is high water?")
        else:
            j.type("when is high water?")
        await j.until(lambda: replies(j))
        if mode == "voice":
            await j.quiet()
        query = await next_query(j, mode)
        assert LINE not in query.text
        assert query.spoken() == [TIDE]


@pytest.mark.parametrize("acted", [False, True])
async def test_a_reply_he_cut_is_said_once_with_the_words_he_heard(rig, acted):
    never = asyncio.Event()
    rig.claude.mind = teller(*([use("list_intentions")] if acted else []), wait(never))
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: "step3" in j.room.heard)
        j.stop()
        await j.until(lambda: replies(j))
        heard = replies(j)[0]["text"].rstrip("…")
        query = await next_query(j)
        assert query.text.count(f"{LINE}: {heard}") == 1
        assert query.text.count(LINE) == 1
        assert (STORY in query.spoken()) == acted
        await j.quiet()
        j.say("and after that next?", after=0.3)
        await j.until(lambda: j.claude.asked("after that"))
        later = j.claude.asked("after that")[-1]
        assert later.holds().count(f"{LINE}: {heard}") == 1
        assert LINE not in later.context


async def test_the_heard_words_move_to_the_draft_that_replaces_one(rig):
    rig.set(turns={"commit_silence_s": 1.2})
    rig.claude.mind = teller()
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: "step3" in j.room.heard)
        j.stop()
        await j.until(lambda: replies(j))
        heard = replies(j)[0]["text"].rstrip("…")
        j.say("tell me about that", after=0.6)
        await j.until(lambda: j.claude.asked("about that"))
        j.say("what comes next?", after=0.2)
        await j.until(lambda: "Yes." in j.heard)
        query = j.claude.asked("next")[-1]
        assert known(query).count(f"{LINE}: {heard}") == 1


async def test_a_line_kept_for_its_action_and_never_played_is_said_as_unheard(rig, monkeypatch):
    def mute(_mouth, text, stop):
        if "Once" in text:
            stop.wait(10)
            return
        yield from spoken(_mouth, text, stop)

    spoken = Mouth.synthesize
    monkeypatch.setattr(Mouth, "synthesize", mute)
    never = asyncio.Event()
    rig.claude.mind = teller(use("list_intentions"), wait(never))
    async with rig.run() as j:
        j.say("tell me a story.")
        await j.until(lambda: any(r[1] == "list_intentions" for r in j.claude.results))
        j.stop()
        query = await next_query(j)
        assert STORY in query.spoken()
        assert query.text.count(UNHEARD) == 1


async def test_a_line_the_voice_could_not_speak_is_said_as_unheard(rig, monkeypatch):
    def broken(_mouth, text, stop):
        if "tide" in text:
            raise RuntimeError("no voice")
        yield from spoken(_mouth, text, stop)

    spoken = Mouth.synthesize
    monkeypatch.setattr(Mouth, "synthesize", broken)
    rig.claude.mind = teller()
    async with rig.run() as j:
        j.say("when is high water?")
        await j.until(lambda: j.claude.results)
        await j.turns_reach(1)
        await j.silence(1.0)
        query = await next_query(j)
        assert query.text.count(UNHEARD) == 1


@pytest.mark.parametrize("mode", ["voice", "text"])
@pytest.mark.parametrize("failure", ["usage", "connection"])
async def test_a_failure_line_is_known_once(rig, mode, failure):
    rig.set(usage={"probe_min_interval_s": 0.3, "probe_max_interval_s": 0.3})
    rig.claude.mind = teller()
    async with rig.run(mode) as j:
        rig.claude.spent = failure == "usage"
        rig.claude.unreachable = failure == "connection"
        if mode == "voice":
            j.say("when is high water?")
        else:
            j.type("when is high water?")
        await j.until(lambda: replies(j))
        if mode == "voice":
            await j.quiet()
        line = replies(j)[0]["text"]
        asked = len(rig.claude.queries)
        rig.claude.spent = rig.claude.unreachable = False
        if failure == "usage":
            probes = lambda: rig.claude.queries[asked:]  # noqa: E731
            await j.until(lambda: probes() and not probes()[0].client.connected)
        query = await next_query(j, mode)
        assert known(query).count(f"{LINE}: {line}") == 1


@pytest.mark.parametrize("when", ["before the summary", "during the summary"])
async def test_the_last_reply_is_known_once_after_a_handover(rig, when):
    summarised = asyncio.Event()
    handing_over(rig, summarised)
    rig.set(responder={"carry_verbatim": 50})
    rig.claude.mind = mind()
    async with rig.run() as j:
        greeting = "hello there " + " ".join(["indeed"] * 35) + "."
        if when == "during the summary":
            await greeted(j, rig, greeting)  # long enough to leave lines for the summary
            await lunch_during_the_summary(j, summarised)
        else:
            await greeted(j, rig)
            first = next(c for c in j.claude.clients if c.kind == "system1")
            await j.until(lambda: not first.connected)
        last = "At noon." if when == "during the summary" else "Yes."
        j.say("thank you.", after=0.4)
        await j.until(lambda: j.claude.asked("thank you"))
        assert known(j.claude.asked("thank you")[-1]).count(f"{LINE}: {last}") == 1


async def test_a_voice_that_fails_midway_keeps_the_words_heard(rig, monkeypatch):
    spoken = Mouth.synthesize

    def broken(mouth, text, stop):
        if "Second" in text:
            raise RuntimeError("no voice")
        yield from spoken(mouth, text, stop)

    monkeypatch.setattr(Mouth, "synthesize", broken)
    gate = asyncio.Event()
    rig.claude.mind = lambda query: (
        [say("Yes.")]
        if "next" in query.prompt
        else [say("First part here."), wait(gate), say("Second part.")]
    )
    async with rig.run() as j:
        j.say("tell me two things.")
        await j.until(lambda: "First part here." in j.heard)
        await j.quiet()
        gate.set()
        await j.turns_reach(2)
        told = j.records()[1]
        assert told["text"] == "First part here.…"
        assert told["was_interrupted"]
        await j.silence(1.0)
        query = await next_query(j)
        assert "Second part." not in query.spoken()
