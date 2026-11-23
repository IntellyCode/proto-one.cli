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
    "Status",
]
IdentityBand = Literal["known", "tentative", "unknown", "assumed"]
FindingSource = Literal["heartbeat", "thought"]
SystemPhase = Literal["waiting", "loading", "ready", "failed", "usage_paused", "closing", "closed"]
SystemName = str
PermissionMode = Literal["safe", "auto"]
Speaker = Literal["user", "assistant"]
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
TranscriptionSource = Literal["key", "tool", "unmute"]
Gaze = Literal["agent", "screen", "away"]
Activity = Literal[
    "absent",
    "sitting",
    "typing",
    "reading",
    "on_phone",
    "leaning_back",
    "gesturing",
    "walking_away",
    "standing",
]
Effort = Literal["low", "medium", "high"]
SelfEffort = Literal["medium", "high"]
ModelAlias = Literal["haiku", "sonnet", "opus"]
Role = Literal[
    "responder",
    "worker",
    "escalation",
    "sleep_agent",
    "sleep_light",
    "lessons",
    "heartbeat",
    "verifier",
    "personality",
    "probe",
    "reflect",
]
ThoughtLevel = Literal["second", "background"]
ThoughtFate = Literal["queued", "voiced", "declined", "absorbed", "expired"]
ThoughtOutcome = Literal["welcomed", "taken_up", "waved_off", "rejected", "unclear"]
ThoughtTarget = Literal["content", "relevance", "timing", "wording", "fidelity", "unclear"]
InjectionKind = Literal[
    "task",
    "second_thought",
    "heartbeat",
    "intention",
    "question",
    "owner_words",
    "status",
    "session",
]
TaskStatus = Literal["queued", "running", "waiting", "done", "failed", "cancelled"]
TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset({"done", "failed", "cancelled"})
WorkerModel = Literal["haiku", "sonnet", "opus"]
TaskDelivery = Literal["now", "on_ask"]
TaskMessageSender = Literal["owner", "quick"]
IntentionStatus = Literal["open", "done", "dropped"]
WorkerNoticeKind = Literal["quiet", "question", "owner_message"]
WorkerStreamKind = Literal["prompt", "text", "call", "result", "question", "agent"]
ProposalSource = Literal["worker", "heartbeat", "intention", "question", "status", "session"]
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
MemoryAuthor = Literal["sleep_agent", "lessons", "responder", "owner"]
Visibility = Literal["private", "shared"]
TraitFamily = Literal[
    "character",
    "voice",
    "taste_ideas",
    "taste_writing",
    "humour_finds_funny",
    "humour_lands",
    "habit",
    "relationship",
    "interest",
]
Feeling = Literal[
    "interest",
    "fascination",
    "amusement",
    "satisfaction",
    "admiration",
    "warmth",
    "boredom",
    "frustration",
    "confusion",
    "embarrassment",
    "unease",
]
HumourType = Literal[
    "understatement",
    "irony_of_convention",
    "absurd_juxtaposition",
    "wordplay",
    "callback",
    "self_deprecation",
    "deadpan_number",
]
Stage = Literal["observation", "candidate", "principle"]
LexiconState = Literal["known", "active", "retired"]
AliasState = Literal["candidate", "active", "blocked", "retired"]
