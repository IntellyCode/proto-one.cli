"""The reflex classes, their definitions and the SDK query the data scripts share."""

import asyncio
import json
import re
from pathlib import Path

from claude_agent_sdk import AssistantMessage, TextBlock, query

from jarvis.config.claude_config import ClaudeConfig
from jarvis.sdk.client_factory import ClientFactory

ROOT = Path(__file__).resolve().parents[2]
CLASSES = [
    "greeting", "how_are_you", "presence_check", "vocative", "task_action", "task_lookup",
    "task_delegate", "reminder", "go_ahead", "understood", "correction", "stop_enough", "thanks",
    "praise", "quick_question", "deep_question", "opinion_request", "status_question",
    "pushback", "statement", "clarify", "good_night", "goodbye", "silence_unfinished",
    "silence_not_for_me",
]  # fmt: skip
SILENT = {"silence_unfinished", "silence_not_for_me"}

DEFINITIONS = """\
greeting: a hello or time-of-day greeting to Jarvis ("Good evening, Jarvis.", "Hello there, Jarvis.").
how_are_you: asks how Jarvis is doing ("How is your day going?").
presence_check: asks whether Jarvis hears or is there, or asks it to say something to test audio ("Jarvis, are you listening?", "Say a few words.", "Is the microphone working?").
vocative: only Jarvis's name, called while he is listening ("Jarvis.", "Jarvis?").
task_action: an instruction to do something on the Mac or in a tool that changes or produces something ("Open the spreadsheet.", "Write the answer to the landlord, but leave it in drafts.", "Shorten the paragraph.").
task_lookup: an instruction or question that needs Jarvis to look something up or read something on the computer, mail, calendar, files or web ("Is there a message from the printer shop?", "Look for the invoice on my disk.", "What meetings do I have on Thursday?").
task_delegate: hands a long job to an agent or starts a research round ("Start a survey of lightweight bicycle frames.", "Let an agent read through every file in that archive.").
reminder: asks to be reminded at a time or after an interval ("Wake me in ten minutes so I leave for the train.").
go_ahead: confirms or releases an action Jarvis proposed or a read-back awaits ("Right, go on.", "Fine, post it.", "Carry on.", "Yes, that works.").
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
statement: thinking aloud or sharing information that makes a finished thought but asks nothing and gives no rule ("I usually water the plants on Sunday evening, once the light is gone ...").
clarify: asks Jarvis to explain, elaborate or say what he meant ("Which year did you have in mind?", "Walk me through the first choice.").
good_night: "Good night." and bedtime farewells.
goodbye: leaving, other farewells ("I am heading out, until later.", "Farewell.").
silence_unfinished: the utterance stops mid-thought: ends in a filler or trailing word ("uh", "um", "so...", "and", "but", "I mean") or is cut mid-sentence.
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
        "summary", effort, model=model, system_prompt=system, cwd=scratch, tools=()
    )
    options.tools = []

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


def reflex_dir(data: Path) -> Path:
    """Returns `<data>/reflex`, the folder the scripts read and write."""
    return data / "reflex"
