"""Literal type aliases shared by every Jarvis contract, and the value sets drawn from them."""

from typing import Literal

TurnState = Literal[
    "idle",
    "user_speaking",
    "user_paused",
    "user_thinking",
    "answer_speaking",
    "interjecting",
]
SPEAKING_STATES: frozenset[TurnState] = frozenset({"answer_speaking", "interjecting"})
EotMode = Literal["normal", "patient"]
SignalTag = Literal[
    "Person",
    "Guest",
    "Typed",
    "Context",
    "Said aloud",
    "Listening",
    "Unspoken",
    "Thinking",
    "Intent",
    "Style",
    "Core",
    "Index",
    "Memory",
    "Task",
    "Hearing",
    "Action",
    "SecondThought",
    "BackgroundThought",
    "Reflection",
    "Tasks",
    "Worker question",
    "Last time",
    "Today",
    "Briefing ready",
    "Approval",
    "Session",
    "Agent",
    "Status",
]
IdentityBand = Literal["known", "tentative", "unknown", "assumed"]
SystemPhase = Literal["waiting", "loading", "ready", "failed", "usage_paused", "closing", "closed"]
SystemName = str
PermissionMode = Literal["safe", "auto"]
Speaker = Literal["user", "assistant"]
TurnSource = Literal["owner", "system1", "interjection", "agent_report"]
Channel = Literal["voice", "text"]
EndOfTurnMode = Literal[
    "confident",
    "gaze_commit",
    "late_commit",
    "hold_expired",
    "text",
    "proactive",
    "barge_in",
    "repair",
]
BridgeSource = Literal["clip_bank", "none"]
ListenReason = Literal["idle", "said_for_else", "owner", "name", "transcribe", "resume"]
TranscriptionSource = Literal["key", "unmute"]
Effort = Literal["low", "medium", "high"]
SelfEffort = Literal["medium", "high"]
Thinking = Literal["adaptive", "disabled"]
ModelAlias = Literal["haiku", "sonnet", "opus"]
Role = Literal["responder", "summary", "memory", "probe", "agent", "exchange"]
AgentStatus = Literal["starting", "running", "idle", "stopped", "failed"]
AgentSender = Literal["owner", "jarvis"]
InjectionKind = Literal["intention", "status", "session", "agent"]
IntentionStatus = Literal["open", "done", "dropped"]
ProposalSource = Literal["intention", "status", "session", "agent"]
ProposalOutcome = Literal["accepted", "deferred", "refused"]
Lane = Literal["bridge", "answer"]
MemoryKind = Literal[
    "episode",
    "fact",
    "preference",
    "reflection",
    "lesson",
    "stance",
    "procedure",
    "anticipation",
    "sleep_log",
    "gist",
    "note",
]
Visibility = Literal["private", "shared"]
HumourType = Literal[
    "understatement",
    "irony_of_convention",
    "absurd_juxtaposition",
    "wordplay",
    "callback",
    "self_deprecation",
    "deadpan_number",
]
LexiconState = Literal["known", "active", "retired"]
AliasState = Literal["candidate", "active", "blocked", "retired"]
