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
SignalTag = Literal[
    "Person",
    "Typed",
    "Context",
    "Said aloud",
    "Hearing",
    "Action",
    "Session",
    "Agent",
    "Status",
]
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
ListenReason = Literal["idle", "said_for_else", "owner", "name", "transcribe", "resume"]
TranscriptionSource = Literal["key", "unmute"]
Effort = Literal["low", "medium", "high"]
SelfEffort = Literal["medium", "high"]
Thinking = Literal["adaptive", "disabled"]
ModelAlias = Literal["haiku", "sonnet", "opus"]
Role = Literal["responder", "summary", "memory", "probe", "agent", "exchange", "interpretation"]
OWN_LIMIT_ROLES: frozenset[Role] = frozenset({"interpretation"})
"""The roles whose spent limit stays their own and leaves the other sessions admitted."""
AgentStatus = Literal["starting", "running", "idle", "stopped", "failed"]
AgentSender = Literal["owner", "jarvis"]
InjectionKind = Literal["intention", "status", "session", "agent"]
IntentionStatus = Literal["open", "done", "dropped"]
