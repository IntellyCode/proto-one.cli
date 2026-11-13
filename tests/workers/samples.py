import json

from jarvis.contracts import TaskRequest, WorkerTaskRecord
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.text_delta import TextDelta

ANSWER = {
    "speech": "The ambiguity aversion page calls it a preference for known risks.",
    "detail": "AmbiguityWiki/wiki/concepts/ambiguity-aversion.md: quote.",
    "sources": ["AmbiguityWiki/wiki/concepts/ambiguity-aversion.md"],
    "confidence": 0.9,
}


def request(task_id: str = "K-1", effort: str = "low") -> TaskRequest:
    return TaskRequest(
        task_id=task_id,
        conversation_id="C-1",
        origin_turn_id="T-1",
        question="What does the wiki say about ambiguity aversion?",
        kind="answer",
        effort=effort,
        created_ts=1_000.0,
        started_by="quick",
    )


def running(
    task_id: str = "K-1", effort: str = "low", session_id: str = "s-1"
) -> WorkerTaskRecord:
    return WorkerTaskRecord(
        **request(task_id, effort).model_dump(exclude={"session_id"}),
        session_id=session_id,
        status="running",
        started_ts=1_001.0,
        finished_ts=None,
        speech=None,
        detail=None,
        sources=[],
        cost_usd=None,
        error=None,
        injected_ids=[],
    )


def reply(text: str, cost: float = 0.1) -> list[SdkMessage]:
    return [
        AssistantText(text=text),
        RunResult(
            session_id="s-1",
            num_turns=2,
            cost_usd=cost,
            stop_reason="end_turn",
            is_error=False,
            result=text,
        ),
    ]


def answer_reply(cost: float = 0.1) -> list[SdkMessage]:
    return reply(json.dumps(ANSWER), cost)


def echoed(prompt: str, messages: list[SdkMessage]) -> list[SdkMessage]:
    """`messages` after the CLI's echo of `prompt`, as one round sends them."""
    return [PromptEcho(text=prompt), *messages]


def long_reply(steps: int = 10_000) -> list[SdkMessage]:
    """A reply that streams for `steps` loop iterations before its answer."""
    return [TextDelta(text=".") for _ in range(steps)] + answer_reply()
