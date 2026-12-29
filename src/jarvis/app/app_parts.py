import asyncio
from typing import Any

from jarvis.agents import Agents
from jarvis.app.loop_watch import LoopWatch
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.shutdown import Shutdown
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.app.startup import Startup
from jarvis.audio import SpeechInput
from jarvis.audio.listening import Listening
from jarvis.audio.transcription import Transcription
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.contracts import TypedMode
from jarvis.intentions import Intentions
from jarvis.interpretation import InterpretationRuns
from jarvis.lexicon import Lexicon
from jarvis.mac import Mac
from jarvis.memory import MemoryStore
from jarvis.memory.text_embedder import TextEmbedder
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.reflex import Reflex
from jarvis.sdk import ClaudeGateway
from jarvis.sessions import Sessions
from jarvis.skills.skills import Skills
from jarvis.speech import SpeechOutput
from jarvis.speech.cues import Cues
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.tools import Access
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.notices import Notices
from jarvis.ui import TerminalUI


class AppParts:
    """The components of one run, set in build order; the wiring lambdas read them at call time.

    Each attribute is set by the builder that constructs it; reading an attribute before its
    builder ran raises `AttributeError`.
    """

    loop_watch: LoopWatch
    bus: EventBus
    embedder: TextEmbedder | None
    memory: MemoryStore
    owner: OwnerName
    time_sense: TimeSense
    prompts: PromptLibrary
    shutdown: Shutdown
    startup: Startup
    reload_store: ReloadStore
    resume: ReloadState | None
    tasks: list[asyncio.Task[Any]]
    dropping: set[asyncio.Task[Any]]
    gateway: ClaudeGateway
    access: Access
    lexicon: Lexicon
    notices: Notices
    mac: Mac
    skills: Skills
    intentions: Intentions
    agents: Agents
    interpretation_runs: InterpretationRuns | None
    trigger: ReloadTrigger
    shutdown_trigger: ShutdownTrigger
    sessions: Sessions | None
    listening: Listening | None
    transcription: Transcription | None
    brain: Brain
    reflex: Reflex | None
    typed: TypedMode
    tts: SpeechOutput | None
    cues: Cues | None
    speech_out: SpeechRouter | TextSpeechOutput
    ui: TerminalUI
    speech_in: SpeechInput | None
    clock: ConversationClock
    controller: TurnController
