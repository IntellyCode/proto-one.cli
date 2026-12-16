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
greeting: a hello or time-of-day greeting to Jarvis ("Good morning, Jarvis.", "Hey Jarvis, hello.").
how_are_you: asks how Jarvis is doing ("How are you doing?").
presence_check: asks whether Jarvis hears or is there, or asks it to say something to test audio ("Jarvis, you there?", "Say something.", "Can you hear me?").
vocative: only Jarvis's name, called while he is listening ("Jarvis.", "Jarvis?").
task_action: an instruction to do something on the Mac or in a tool that changes or produces something ("Open the notes app.", "Draft the reply, but keep it unsent.", "Rewrite the email.").
task_lookup: an instruction or question that needs Jarvis to look something up or read something on the computer, mail, calendar, files or web ("Do I have any new email?", "Find it on my computer.", "What is on my calendar today?").
task_delegate: hands a long job to an agent or starts a research round ("Begin a research round on ...", "Have an agent go through the whole folder.").
reminder: asks to be reminded at a time or after an interval ("Remind me in one minute to ...").
go_ahead: confirms or releases an action Jarvis proposed or a read-back awaits ("Yes, go ahead.", "Okay, send.", "Proceed.", "Yes, do that.").
understood: a standing rule, preference, fact to keep, or a reproach about style that Jarvis acknowledges and adopts ("From now on keep answers to one line.", "I always mean the blue folder.", "Skip the narration.", "You do not need to list every change you made."). Style reproaches belong here.
correction: the owner says Jarvis got something wrong or misunderstood ("That is not what I asked.", "You made a mistake.").
stop_enough: a refusal, a stop or a cancel ("No.", "That's enough.", "Don't add it to my reminders.", "Stop.").
thanks: thanks to Jarvis ("Thank you, Jarvis.").
praise: praise or appreciation of Jarvis's work or memory ("Exactly. You're getting it.", "I'm impressed you kept that.").
quick_question: a short factual question answerable in a sentence or two ("What time is it?", "What is a ball bearing?").
deep_question: a reflective, open, why/how question that needs real thought, or a long question ("What would make your answers clearer?", a long why/how).
opinion_request: asks what Jarvis thinks or whether he agrees ("Do you agree or disagree?", "What do you think?").
status_question: asks about the state of earlier or running work ("Did you finish the bakery search?", "Is the agent done?").
pushback: the owner disagrees with or challenges what Jarvis or someone proposed and argues a point ("Wait a second. Hot water without a valve ...").
statement: thinking aloud or sharing information that makes a finished thought but asks nothing and gives no rule ("I also run the dishwasher at night with the lights off ...").
clarify: asks Jarvis to explain, elaborate or say what he meant ("What do you mean by that date?", "Explain the second option.").
good_night: "Good night." and bedtime farewells.
goodbye: leaving, other farewells ("I'm off, see you later.", "Bye.").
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
