from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.prompt_echo import PromptEcho
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from jarvis.sdk.thinking_delta import ThinkingDelta
from jarvis.sdk.thinking_started import ThinkingStarted
from jarvis.sdk.tool_call import ToolCall
from jarvis.sdk.tool_input_delta import ToolInputDelta
from jarvis.sdk.tool_outcome import ToolOutcome
from jarvis.sdk.tool_started import ToolStarted

SdkMessage = (
    TextDelta
    | ThinkingStarted
    | ThinkingDelta
    | ToolStarted
    | ToolInputDelta
    | ToolCall
    | AssistantText
    | PromptEcho
    | ToolOutcome
    | RunResult
)
