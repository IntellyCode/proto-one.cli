import itertools
import json

from jarvis.brain.responder_session import SPEAK_TOOL
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted

CALLS = itertools.count(1)


def speak(*pieces: str, call_id: str | None = None) -> list[SdkMessage]:
    """Returns the messages of one `speak` call whose `text` is `pieces` joined.

    The call opens with its start, streams its JSON input one fragment per piece, completes with
    its whole input and ends with its outcome.
    """
    call_id = call_id or f"toolu-speak-{next(CALLS)}"
    fragments = [json.dumps(piece)[1:-1] for piece in pieces]
    fragments[0] = '{"text": "' + fragments[0]
    fragments[-1] += '"}'
    return [
        ToolStarted(name=SPEAK_TOOL, tool_use_id=call_id),
        *(
            ToolInputDelta(name=SPEAK_TOOL, tool_use_id=call_id, partial_json=fragment)
            for fragment in fragments
        ),
        ToolCall(name=SPEAK_TOOL, input={"text": "".join(pieces)}, id=call_id),
        ToolOutcome(tool_use_id=call_id, text="queued as S1", is_error=False),
    ]


def repeat(speech_id: str, call_id: str | None = None) -> list[SdkMessage]:
    """Returns the messages of one `speak` call that repeats the line `speech_id`."""
    call_id = call_id or f"toolu-speak-{next(CALLS)}"
    return [
        ToolStarted(name=SPEAK_TOOL, tool_use_id=call_id),
        ToolInputDelta(
            name=SPEAK_TOOL, tool_use_id=call_id, partial_json=json.dumps({"repeat": speech_id})
        ),
        ToolCall(name=SPEAK_TOOL, input={"repeat": speech_id}, id=call_id),
        ToolOutcome(tool_use_id=call_id, text="queued as S2", is_error=False),
    ]
