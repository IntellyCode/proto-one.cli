"""The reflex classes, their definitions and the SDK query the data scripts share."""

import argparse
import asyncio
import json
import re
from pathlib import Path

from claude_agent_sdk import AssistantMessage, TextBlock, query

from jarvis.config.claude_config import ClaudeConfig
from jarvis.sdk.claude_gateway import MUTATING_TOOLS
from jarvis.sdk.client_factory import ClientFactory

ROOT = Path(__file__).resolve().parents[2]
BRIEFS = Path(__file__).resolve().parent / "briefs"
CLASSES = [
    "greeting", "how_are_you", "presence_check", "task_action", "task_lookup", "task_delegate",
    "reminder", "go_ahead", "understood", "correction", "stop_enough", "thanks", "praise",
    "quick_question", "deep_question", "opinion_request", "status_question", "pushback",
    "statement", "sympathy", "clarify", "good_night", "goodbye", "silence_unfinished",
    "silence_not_for_me", "silence_backchannel",
]  # fmt: skip
SILENT = {"silence_unfinished", "silence_not_for_me"}
FAMILY = {
    "greeting": "done", "how_are_you": "now", "presence_check": "done", "task_action": "wait",
    "task_lookup": "wait", "task_delegate": "wait", "reminder": "wait", "go_ahead": "wait",
    "understood": "done", "correction": "now", "stop_enough": "done", "thanks": "done",
    "praise": "now", "quick_question": "now", "deep_question": "now", "opinion_request": "now",
    "status_question": "wait", "pushback": "now", "statement": "now", "sympathy": "now",
    "clarify": "now", "good_night": "done", "goodbye": "done", "silence_unfinished": "silence",
    "silence_not_for_me": "silence", "silence_backchannel": "silence",
}  # fmt: skip

DEFINITIONS = """\
greeting: a hello or time-of-day greeting to Jarvis ("Good evening, Jarvis.", "Hello there, Jarvis.").
how_are_you: asks how Jarvis is doing ("How is your day going?").
presence_check: asks whether the assistant hears or is there, calls only its name while it listens, or asks it to say something to test audio ("{A}, are you listening?", "{A}.", "{A}?", "Say a few words.", "Is the microphone working?").
task_action: an instruction to do something on the Mac or in a tool that changes or produces something ("Open the spreadsheet.", "Write the answer to the landlord, but leave it in drafts.", "Shorten the paragraph.").
task_lookup: an instruction or question that needs Jarvis to look something up or read something on the computer, mail, calendar, files or web ("Is there a message from the printer shop?", "Look for the invoice on my disk.", "What meetings do I have on Thursday?").
task_delegate: hands a long job to an agent or starts a research round ("Start a survey of lightweight bicycle frames.", "Let an agent read through every file in that archive.").
reminder: asks to be reminded at a time or after an interval ("Wake me in ten minutes so I leave for the train.").
go_ahead: confirms or releases an action the assistant proposed or a read-back awaits; needs a proposal, offer or read-back in the assistant's previous line ("Right, go on.", "Fine, post it.", "Carry on.", "Yes, that works."). "Yeah." after an open question is statement, never go_ahead.
understood: a standing rule, preference, fact to keep, or a reproach about style that Jarvis acknowledges and adopts ("From now on answer in two sentences at most.", "By the report I always mean the green one.", "Leave out the preamble.", "Skip repeating each step you took."). Style reproaches belong here.
correction: the owner says Jarvis got something wrong or misunderstood ("That was a different question.", "You got the date wrong.").
stop_enough: a refusal, a stop or a cancel ("No.", "That will do.", "Leave it off the shopping list.", "Halt.").
thanks: thanks to Jarvis ("Many thanks, Jarvis.").
praise: praise or appreciation of Jarvis's work or memory ("Precisely. You have the idea now.", "Good that you remembered the figure.").
quick_question: a short factual question answerable in a sentence or two ("What day of the week is the fifth?", "What is a gearbox ratio?").
deep_question: a reflective, open, why/how question that needs real thought, or a long question ("Why do bridges sway in the wind?", a long why/how).
opinion_request: asks what Jarvis thinks or whether he agrees ("Would you say that is wise?", "Where do you stand on this?").
status_question: asks about the state of earlier or running work ("Has the invoice search come back yet?", "Is the second agent through?").
pushback: the owner disagrees with or challenges what Jarvis or someone proposed and argues a point ("Hold on. A pump with no filter would clog ...").
statement: thinking aloud or sharing information that makes a finished thought but asks nothing and gives no rule; also an answer to a question the assistant just asked, when the answer releases no proposed action ("Yeah." or "Not tired at all." after "Is it racing thoughts?"; "I usually water the plants on Sunday evening, once the light is gone ...").
sympathy: the owner shares a trouble, a complaint about his own state or day, bad news, or frustration about something that happened to him, and asks nothing ("Another sleepless night, I'm wiped out.", "The printer ate my thesis draft.", "I feel awful today."). The fitting first sound is sympathy ("I'm sorry to hear that, sir.").
clarify: asks Jarvis to explain, elaborate or say what he meant ("Which year are you thinking of?", "Walk me through the first choice.").
good_night: "Good night." and bedtime farewells. An actual farewell only: a sentence that mentions sleep or leaving without taking leave ("If I had the answer I'd be in bed by now.") is never a farewell.
goodbye: leaving, other farewells ("I am heading out, until later.", "Farewell."). An actual farewell only: a sentence that mentions sleep or leaving without taking leave ("If I had the answer I'd be in bed by now.") is never a farewell.
silence_unfinished: the utterance stops mid-thought: ends in a filler or trailing word ("uh", "um", "so...", "and", "but", "I mean") or is cut mid-sentence.
silence_backchannel: a closing backchannel or stray fragment with nothing addressable ("okay", "yeah", "mm", "right", "got it" after a result, a finished answer, an explanation or an apology; one-to-three-word fragments with no addressee). The assistant says nothing.
silence_not_for_me: talk addressed to someone else, text dictated for another recipient, a remark to himself, a stray noise or fragment with no addressee, or the command "mute".
"""


def factory() -> ClientFactory:
    cfg = ClaudeConfig(
        config_dir=None, permissions="safe", request_timeout_s=60, request_retries=1,
        tool_timeout_s=60, roles={"summary": "claude-sonnet-5-5", "responder": "claude-sonnet-5-5"},
    )  # fmt: skip
    return ClientFactory(cfg)


async def ask(system: Path, prompt: str, model: str, effort: str = "low", sem=None) -> str:
    """One query under Jarvis's session invariants (strict MCP, no persistence, no tools).

    The working directory is `scratch_cwd` beside `system`, which is a file of the reflex folder.
    """
    scratch = system.parent / "scratch_cwd"
    scratch.mkdir(parents=True, exist_ok=True)
    options = factory().options(
        model=model,
        effort=effort,
        system_prompt=system,
        cwd=scratch,
        persist=False,
        tools=[],
        disallowed_tools=list(MUTATING_TOOLS),
        permission_mode="dontAsk",
    )

    async def run() -> str:
        text = []
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                text += [b.text for b in message.content if isinstance(b, TextBlock)]
        return "".join(text)

    for attempt in range(3):
        try:
            if sem is None:
                return await run()
            async with sem:
                return await run()
        except Exception as error:  # noqa: BLE001
            print("retry", attempt, repr(error)[:200], flush=True)
            await asyncio.sleep(3)
    return ""


def json_in(text: str):
    found = re.search(r"(\[.*\]|\{.*\})", text, re.S)
    return json.loads(found.group(1)) if found else None


def parse_args(doc: str | None, argv: list[str] | None, steps: list[str] | None = None):
    """Parses `[step] [--data <data folder>]`; `step` is one of `steps` when given."""
    parser = argparse.ArgumentParser(description=doc)
    if steps:
        parser.add_argument("step", choices=steps)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    return parser.parse_args(argv)


def reflex_dir(data: Path) -> Path:
    """Returns `<data>/reflex`, the folder the scripts read and write."""
    return data / "reflex"


def v3_dir(data: Path) -> Path:
    """Returns `<data>/reflex/v3`, the folder the v3 scripts read and write."""
    return reflex_dir(data) / "v3"


def v31_dir(data: Path) -> Path:
    """Returns `<data>/reflex/v31`, the folder the v3.1 scripts read and write."""
    return reflex_dir(data) / "v31"


def v31_test_dir(data: Path) -> Path:
    """Returns `<data>/reflex/v31_test`, the folder of the independent test set."""
    return reflex_dir(data) / "v31_test"


def stage_prompt(name: str, v3: Path, source: Path = BRIEFS) -> Path:
    """Copies the system prompt `name` of `source` into the folder `v3` and returns the copy.

    `ask` runs in a scratch folder beside the prompt file, so the prompt lives in the data folder.
    """
    v3.mkdir(parents=True, exist_ok=True)
    target = v3 / name
    target.write_text((source / name).read_text())
    return target
