import asyncio
from collections import deque
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.aside import Aside
from jarvis.brain.aside_validator import AsideValidator
from jarvis.brain.thinking_narrator import ThinkingNarrator
from jarvis.config import JarvisConfig
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted

NARRATOR = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").narrator
QUESTION = "Can maxmin ambiguity aversion alone explain holding few assets?"
FIRST = "I'm recalling how maxmin preferences create a kink at zero holding of an asset. " * 2
ASIDE = "Hm, whether the kink at the origin carries it"
WAIT = "Give me a few more seconds on this"
SAID = "Hm. Two sides to that, really."
VOICE = "- I tend to say actually when I correct course."
RESULT = RunResult(
    session_id="n-1", num_turns=1, cost_usd=0.0002, stop_reason="end_turn", is_error=False,
    result="",
)


class StubSession:
    """Narrator session that answers each `ask()` with the next scripted reply.

    While `hold` is set, a reply waits until `release` is set or `interrupt()` ends it. `asked`
    is set at each `ask()`; `served[n]` is set once the n-th reply has been streamed.
    """

    def __init__(self, replies: list[str], hold: bool = False):
        self.replies = deque(replies)
        self.hold = hold
        self.release = asyncio.Event()
        self.asked = asyncio.Event()
        self.served = [asyncio.Event() for _ in replies]
        self.prompts: list[str] = []
        self.interrupts = 0
        self.closed = False
        self._cut = asyncio.Event()

    async def ask(self, prompt: str):
        """Records `prompt` and streams the next reply."""
        self.prompts.append(prompt)
        self._cut = asyncio.Event()
        self.asked.set()
        if self.hold:
            waits = [asyncio.create_task(event.wait()) for event in (self.release, self._cut)]
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            for wait in waits:
                wait.cancel()
            if self._cut.is_set():
                return
        yield TextDelta(text=self.replies.popleft())
        yield RESULT
        self.served[len(self.prompts) - 1].set()

    async def interrupt(self):
        """Ends a waiting reply."""
        self.interrupts += 1
        self._cut.set()

    async def close(self):
        """Marks the session closed."""
        self.closed = True


class StubGateway:
    """Gateway that hands out `session` on every open, or raises while `fail` is set."""

    def __init__(self, session: StubSession | None, fail: bool = False):
        self.session = session
        self.fail = fail
        self.opens: list[dict[str, Any]] = []

    async def open(self, role, effort, job_id, **options) -> StubSession:
        """Records the arguments and returns the session."""
        self.opens.append({"role": role, "effort": effort, "job_id": job_id, **options})
        if self.fail:
            raise RuntimeError("connect failed")
        return self.session


class Speaker:
    """Whether Jarvis is playing, as the narrator samples it."""

    def __init__(self):
        self.on = False

    def __call__(self) -> bool:
        """Returns whether Jarvis is playing."""
        return self.on


async def voice() -> str:
    return VOICE


def narrator(
    gateway: StubGateway, tmp_path: Path, speaker: Speaker | None = None, **update
) -> ThinkingNarrator:
    timing = {"aside_gap_s": 0.05, "min_gap_s": 0.05, "wait_after_s": 60.0}
    config = NARRATOR.model_copy(update=timing | update)
    validator = AsideValidator(config.min_words, config.max_words, "Denis")
    return ThinkingNarrator(
        gateway,
        config,
        validator,
        voice,
        speaker or Speaker(),
        tmp_path / "narrator.md",
        tmp_path / "bridge",
        "Denis",
    )


async def mind(*steps):
    for step in steps:
        if isinstance(step, asyncio.Event):
            await step.wait()
        elif isinstance(step, float):
            await asyncio.sleep(step)
        else:
            yield step


async def relay(
    subject: ThinkingNarrator, question: str | None, events, *seen, said: list[str] = ()
) -> list:
    interrupts: list[int] = []
    waiting = deque(seen)

    async def interrupt():
        interrupts.append(1)

    items = []
    async for item in subject.narrate(question, list(said), events, interrupt):
        items.append(item)
        if isinstance(item, Aside) and waiting:
            waiting.popleft().set()
    assert interrupts == []
    return items


async def test_a_reply_without_thinking_relays_the_answer_and_opens_nothing(tmp_path):
    gateway = StubGateway(None)
    events = mind(TextDelta(text="Hello, "), TextDelta(text="Denis."))
    items = await relay(narrator(gateway, tmp_path), QUESTION, events)
    assert items == [TextDelta(text="Hello, "), TextDelta(text="Denis.")]
    assert gateway.opens == []


async def test_a_quick_answer_after_thinking_speaks_nothing_and_asks_nothing(tmp_path):
    session = StubSession([ASIDE])
    events = mind(ThinkingStarted(), ThinkingDelta(text="Easy one."), TextDelta(text="Hi."))
    items = await relay(narrator(StubGateway(session), tmp_path), QUESTION, events)
    assert items == [TextDelta(text="Hi.")]
    assert session.prompts == []


async def test_a_thought_is_phrased_to_the_owner_and_released_after_silence(tmp_path):
    session = StubSession([ASIDE])
    gateway = StubGateway(session)
    aside = asyncio.Event()
    events = mind(ThinkingStarted(), ThinkingDelta(text=FIRST), aside, TextDelta(text="Partly."))
    items = await relay(narrator(gateway, tmp_path), QUESTION, events, aside, said=[SAID])
    assert items == [Aside(text=f"{ASIDE}."), TextDelta(text="Partly.")]
    (prompt,) = session.prompts
    assert prompt.startswith(f"How you talk now:\n{VOICE}\n")
    assert f'Denis said to you: "{QUESTION}"' in prompt
    assert f"Said aloud so far: {SAID}" in prompt
    assert f"What you are thinking now:\n{FIRST.strip()}" in prompt
    assert "asked" not in prompt
    options = gateway.opens[0]
    assert (options["role"], options["effort"], options["max_turns"]) == ("bridge", "low", 1)
    assert options["max_budget_usd"] == NARRATOR.max_budget_usd
    assert session.closed


async def test_a_held_aside_waits_while_jarvis_speaks_and_drops_at_the_answer(tmp_path):
    session = StubSession([ASIDE])
    speaker = Speaker()
    speaker.on = True
    events = mind(
        ThinkingStarted(), ThinkingDelta(text=FIRST), session.served[0], 0.3,
        TextDelta(text="Partly."),
    )
    items = await relay(narrator(StubGateway(session), tmp_path, speaker), QUESTION, events)
    assert items == [TextDelta(text="Partly.")]


async def test_asides_keep_min_gap_s_start_to_start(tmp_path):
    session = StubSession([ASIDE, "Well, the learning side matters more"])
    events = mind(
        ThinkingStarted(), ThinkingDelta(text=FIRST), session.served[0], 0.2,
        ThinkingDelta(text="Now the learning case, and whether the effect fades as data comes. "),
        0.3, TextDelta(text="Partly."),
    )
    subject = narrator(StubGateway(session), tmp_path, min_gap_s=10.0)
    items = await relay(subject, QUESTION, events)
    assert items == [Aside(text=f"{ASIDE}."), TextDelta(text="Partly.")]
    assert len(session.prompts) == 2


@pytest.mark.parametrize(
    "reply",
    [
        "SKIP",
        "Checking the 73 newton tension",
        "Taking a careful moment with this one",
        "Denis is reaching for a name here",
        "So the answer is the kink at zero",
    ],
)
async def test_rejected_and_skipped_asides_stay_silent(tmp_path, reply):
    session = StubSession([reply])
    events = mind(
        ThinkingStarted(), ThinkingDelta(text=FIRST), session.served[0], 0.2,
        TextDelta(text="Partly."),
    )
    items = await relay(narrator(StubGateway(session), tmp_path), QUESTION, events)
    assert items == [TextDelta(text="Partly.")]


async def test_a_long_aside_is_spoken_as_its_first_clause(tmp_path):
    long = "Kinks in the utility are where the band comes from, and that carries all of it here"
    session = StubSession([long])
    aside = asyncio.Event()
    events = mind(ThinkingStarted(), ThinkingDelta(text=FIRST), aside, TextDelta(text="Partly."))
    items = await relay(narrator(StubGateway(session), tmp_path), QUESTION, events, aside)
    assert items == [
        Aside(text="Kinks in the utility are where the band comes from."),
        TextDelta(text="Partly."),
    ]


async def test_a_long_think_without_an_excerpt_asks_once_for_more_time(tmp_path):
    session = StubSession([WAIT])
    seen = asyncio.Event()
    events = mind(ThinkingStarted(), seen, 0.2, TextDelta(text="Partly."))
    subject = narrator(StubGateway(session), tmp_path, wait_after_s=0.1)
    items = await relay(subject, QUESTION, events, seen)
    assert items == [Aside(text=f"{WAIT}."), TextDelta(text="Partly.")]
    (prompt,) = session.prompts
    assert "Ask Denis for a little more time" in prompt


async def test_the_first_answer_word_drops_the_aside_being_phrased(tmp_path):
    session = StubSession([ASIDE], hold=True)
    events = mind(
        ThinkingStarted(),
        ThinkingDelta(text=FIRST),
        session.asked,
        TextDelta(text="Partly."),
        TextDelta(text=" Only with asymmetry."),
    )
    items = await relay(narrator(StubGateway(session), tmp_path), QUESTION, events)
    assert items == [TextDelta(text="Partly."), TextDelta(text=" Only with asymmetry.")]
    assert session.interrupts == 1
    assert session.closed


async def test_thinking_after_the_answer_starts_is_left_unnarrated(tmp_path):
    session = StubSession([ASIDE])
    gateway = StubGateway(session)
    events = mind(
        TextDelta(text="Partly."),
        ThinkingStarted(),
        ThinkingDelta(text=FIRST + "\n\n"),
        TextDelta(text=" More."),
    )
    items = await relay(narrator(gateway, tmp_path), QUESTION, events)
    assert items == [TextDelta(text="Partly."), TextDelta(text=" More.")]
    assert gateway.opens == []


async def test_no_question_or_a_disabled_narrator_relays_without_asides(tmp_path):
    for question, enabled in ((None, True), (QUESTION, False)):
        gateway = StubGateway(StubSession([ASIDE]))
        events = mind(ThinkingStarted(), ThinkingDelta(text=FIRST + "\n\n"), TextDelta(text="Ok."))
        subject = narrator(gateway, tmp_path, enabled=enabled)
        subject.start()
        items = await relay(subject, question, events)
        assert items == [TextDelta(text="Ok.")]
        assert len(gateway.opens) == (1 if enabled else 0)
        await subject.close()


async def test_a_narrator_that_fails_to_open_leaves_the_answer_whole(tmp_path):
    gateway = StubGateway(None, fail=True)
    subject = narrator(gateway, tmp_path)
    events = mind(ThinkingStarted(), ThinkingDelta(text=FIRST + "\n\n"), 0.2, TextDelta(text="Ok."))
    items = await relay(subject, QUESTION, events)
    await subject.close()
    assert items == [TextDelta(text="Ok.")]


async def test_start_connects_the_first_turn_s_session_and_close_closes_the_next(tmp_path):
    session = StubSession([ASIDE])
    gateway = StubGateway(session)
    subject = narrator(gateway, tmp_path)
    subject.start()
    await asyncio.sleep(0)
    assert len(gateway.opens) == 1
    events = mind(ThinkingStarted(), ThinkingDelta(text=FIRST), session.served[0], 0.2,
                  TextDelta(text="Ok."))
    await relay(subject, QUESTION, events)
    assert len(gateway.opens) == 2
    session.closed = False
    await subject.close()
    assert session.closed


async def test_an_error_in_the_mind_stream_reaches_the_caller(tmp_path):
    async def broken():
        yield TextDelta(text="One.")
        raise RuntimeError("mind failed")

    subject = narrator(StubGateway(StubSession([])), tmp_path)

    async def interrupt():
        pass

    with pytest.raises(RuntimeError, match="mind failed"):
        async for _ in subject.narrate(QUESTION, [], broken(), interrupt):
            pass


async def test_closing_the_relay_early_interrupts_the_mind_and_waits_for_its_stream(tmp_path):
    stopped = asyncio.Event()
    finished = []

    async def events():
        yield TextDelta(text="One.")
        await stopped.wait()
        finished.append(True)

    async def interrupt():
        stopped.set()

    stream = narrator(StubGateway(None), tmp_path).narrate(QUESTION, [], events(), interrupt)
    assert await anext(stream) == TextDelta(text="One.")
    await stream.aclose()
    assert stopped.is_set()
    assert finished == [True]
