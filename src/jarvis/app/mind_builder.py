import asyncio
import random
import time

from jarvis.agents import Agents
from jarvis.agents.agent_tools import AgentTools
from jarvis.app.app_parts import AppParts
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.audio.listening import Listening
from jarvis.audio.text_listening import TextListening
from jarvis.audio.transcription import Transcription
from jarvis.badge import TranscriptionBadge
from jarvis.brain import Brain
from jarvis.brain.lexicon_tools import LexiconTools
from jarvis.brain.owner_tools import OwnerTools
from jarvis.brain.record_tools import RecordTools
from jarvis.brain.thread_tools import ThreadTools
from jarvis.config import JarvisConfig
from jarvis.intentions import Intentions
from jarvis.mac.clipboard import Clipboard
from jarvis.mac.text_typer import TextTyper
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.thread_folder import ThreadFolder
from jarvis.personality.preset import (
    Preset,
    default_preferences_path,
    preset_path,
    reflex_path,
)
from jarvis.personality.standing_sections import StandingSections
from jarvis.reflex import Reflex
from jarvis.reflex.reflex_features import ReflexFeatures
from jarvis.reflex.reflex_head import GATE_WEIGHTS, WEIGHTS, ReflexHead
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import ReflexPhrases
from jarvis.sessions import Sessions
from jarvis.sessions.session_tools import SessionTools
from jarvis.turns.riders import Riders


class MindBuilder:
    """Builds the mind of a run: the brain with every tool System 1 holds.

    It sets `Agents` over the brain's write roots, the intentions, the reload trigger, the
    shutdown trigger, the `Reflex` when `reflex.enabled` (the head over the shipped weights and
    the preset's phrases), the `Sessions` bridge when `sessions.enabled`, the voice-mode `Listening`
    gate (or the `TextListening` port under `ui.typed_as_spoken`) and, when `ui.global_keys`
    binds `transcribe`, transcription with its badge (over the Mac part's typer, or one of its
    own), the riders, and the brain, whose tools are the Mac tools,
    the send gate, the screen tools, `mute`, `reload` and `shut_down`, `off_record`,
    `lexicon_correct`, the intention tools, `recall_thread`, the agent tools of `Agents` and the
    Claude Code session tools, and whose plugins are the owner's skills root
    `owner_plugin_dir`, and whose `judged` set is `MacTools.judged()` with `SessionTools.JUDGED`
    when the `Sessions` bridge is on; then it restores the brain from the saved state. It reads the
    parts of `CoreBuilder` and `ToolsBuilder`; its wiring lambdas read the brain, the turn
    controller and the speech parts at call time.
    """

    def __init__(self, config: JarvisConfig, voice: bool):
        self._config = config
        self._voice = voice

    def build(self, parts: AppParts):
        """Sets the mind's parts.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` and `ToolsBuilder` set.
        """
        config = self._config
        memory = parts.memory
        parts.intentions = Intentions(
            memory.database,
            propose=lambda proposal: parts.controller.propose_speech(proposal),
            parse=lambda text: parts.brain.personality.time.parse(text),
            time_text=lambda ts: parts.brain.personality.time.local(ts).strftime("%a %d %b %H:%M"),
            conversation=lambda: parts.brain.responder.origin,
            delivered=lambda since: memory.proposals.delivered_refs(since),
        )
        parts.trigger = ReloadTrigger(
            lambda: parts.ui.wait_reload(), lambda: parts.ui.clear_reload()
        )
        parts.shutdown_trigger = ShutdownTrigger()
        self_tools = SelfTools(
            parts.trigger,
            parts.shutdown_trigger,
            lambda: parts.brain.responder.origin[1],
            lambda: parts.cues.chime() if parts.cues is not None else None,
        )
        parts.sessions = (
            Sessions(
                config.sessions,
                parts.bus,
                owner_label=parts.owner.label,
                claude_config_dir=config.claude.config_dir,
            )
            if config.sessions.enabled
            else None
        )
        parts.listening = None
        parts.transcription = None
        if self._voice:

            def drop_listening_utterance() -> None:
                task = asyncio.get_running_loop().create_task(parts.controller.drop_utterance())
                parts.dropping.add(task)
                task.add_done_callback(parts.dropping.discard)

            parts.listening = Listening(
                config.listen,
                parts.bus,
                lambda: parts.speech_out.speaking(),
                lambda muted: parts.speech_in.set_user_muted(muted),
                drop_listening_utterance,
            )
            if "transcribe" in (config.ui.global_keys or {}):
                parts.transcription = Transcription(
                    parts.bus,
                    lambda: parts.listening,
                    lambda: parts.speech_in,
                    parts.mac.typer or _typer(),
                    TranscriptionBadge(config.paths.data_dir / "badge.json"),
                )
        elif config.ui.typed_as_spoken:
            parts.listening = TextListening()
        parts.riders = Riders()
        writes = (
            [config.paths.wiki_dir, config.paths.workspace_dir]
            if config.claude.permissions == "auto"
            else []
        )
        parts.agents = Agents(
            config.agents,
            config.paths,
            parts.gateway,
            parts.bus,
            parts.owner,
            parts.prompts,
            parts.skills,
            StandingSections(
                MemoryFolder(
                    config.paths.data_dir / "memory",
                    config.owner_skills_dir,
                    config.memory_file.max_chars,
                ),
                default_preferences_path(config.paths.config_dir, config.personality.preset),
                parts.owner,
            ),
            parts.policy,
            parts.mac.tools.tools,
            lambda: parts.brain.responder.origin[0],
            config.listen.name,
            list(writes),
            config.claude.tool_timeout_s,
        )
        parts.agents.load()
        parts.reflex = (
            Reflex(
                parts.embedder,
                ReflexHead(GATE_WEIGHTS),
                ReflexHead(WEIGHTS),
                ReflexInput(
                    config.listen.name,
                    Preset(
                        preset_path(config.paths.config_dir, config.personality.preset)
                    ).aliases,
                ),
                ReflexFeatures(),
                ReflexPhrases(
                    reflex_path(config.paths.config_dir, config.personality.preset),
                    config.reflex.long_words,
                ),
                lambda: parts.time_sense.local(time.time()),
                config.reflex.gate_threshold,
                config.reflex.class_threshold,
                random.Random(),
            )
            if config.reflex.enabled
            else None
        )
        parts.brain = Brain(
            config,
            parts.gateway,
            memory,
            parts.bus,
            parts.owner,
            lambda: parts.speech_out.unplayed_s(),
            policy=parts.policy,
            tool_summary="\n".join(
                [
                    *parts.mac.summary(),
                    AgentTools.SUMMARY,
                    *([] if parts.sessions is None else [SessionTools.SUMMARY]),
                    *(
                        f"- {name}: the tools of the {name} server."
                        for name in config.responder.mcp_servers
                    ),
                ]
            ),
            held=parts.intentions.held,
            listening=parts.listening,
            speakers=parts.runs,
            riders=parts.riders,
            extra=[
                *parts.mac.tools.tools(),
                *self_tools.tools,
                *RecordTools(memory.turns, lambda: parts.brain.responder.origin).tools,
                *LexiconTools(parts.lexicon).tools,
                *OwnerTools(parts.owner).tools,
                *parts.intentions.tools(),
                *ThreadTools(
                    ThreadFolder(config.paths.data_dir / "memory" / "threads")
                ).tools,
                *parts.agents.tools,
                *([] if parts.sessions is None else parts.sessions.tools),
            ],
            chrome=None if parts.mac.chrome is None else parts.mac.chrome.ready,
            write_roots=list(writes),
            plugins=parts.skills.plugins(),
            judged=parts.mac.tools.judged()
            | (frozenset() if parts.sessions is None else SessionTools.JUDGED),
            reflex=parts.reflex,
        )
        parts.skills.log_loaded()
        if parts.resume is not None:
            parts.brain.restore(parts.resume.mind, parts.resume.conversation_id)


def _typer() -> TextTyper:
    import AppKit
    import ApplicationServices
    import Quartz

    return TextTyper(
        ApplicationServices, AppKit, Quartz, Clipboard(AppKit.NSPasteboard.generalPasteboard())
    )
