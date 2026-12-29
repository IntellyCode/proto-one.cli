import asyncio
import random
import time
from functools import partial

from jarvis.agents import Agents
from jarvis.agents.agent_tools import AgentTools
from jarvis.app.app_parts import AppParts
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.audio.listening import Listening
from jarvis.audio.text_listening import TextListening
from jarvis.audio.transcription import Transcription
from jarvis.brain import Brain
from jarvis.brain.lexicon_tools import LexiconTools
from jarvis.brain.owner_tools import OwnerTools
from jarvis.brain.record_tools import RecordTools
from jarvis.brain.thread_tools import ThreadTools
from jarvis.config import JarvisConfig
from jarvis.intentions import Intentions
from jarvis.interpretation import InterpretationRuns
from jarvis.mac.osa_runner import OsaRunner
from jarvis.machine.machine import Machine
from jarvis.notes import Notes
from jarvis.personality.preset import (
    Preset,
    default_preferences_path,
    preset_path,
    reflex_path,
)
from jarvis.personality.standing_sections import StandingSections
from jarvis.reflex import Reflex
from jarvis.reflex.reflex import CLASS_THRESHOLD, GATE_THRESHOLD
from jarvis.reflex.reflex_features import ReflexFeatures
from jarvis.reflex.reflex_head import GATE_WEIGHTS, WEIGHTS, ReflexHead
from jarvis.reflex.reflex_input import ReflexInput
from jarvis.reflex.reflex_phrases import ReflexPhrases
from jarvis.sessions import Sessions
from jarvis.sessions.session_tools import SessionTools
from jarvis.turns.notices import Notices


class MindBuilder:
    """Builds the mind of a run: the brain with every tool System 1 holds.

    It builds the `Notes` once, whose interpretations are stamped in the configured zone, and, when
    `experimental.interpretation.enabled`, the `InterpretationRuns`, which opens files with the
    Mac's
    `open`. It sets `Agents` over the run's `Access`, the intentions, the reload
    trigger, the shutdown trigger, the `Reflex` when `reflex.enabled` and the machine has an
    embedder (the head over the shipped weights and the preset's phrases), the `Sessions` bridge
    when `sessions.enabled`, the voice-mode `Listening` gate (or the `TextListening` port under
    `ui.typed_as_spoken`) and, when `ui.global_keys` binds `transcribe` and the machine has a typer,
    transcription over that typer, with the machine's badge, the `Notices`, and the brain, whose
    tools are the Mac tools, the send gate, the screen tools, `mute`, `reload` and `shut_down`,
    `off_record`, `lexicon_correct`, the intention tools, `recall_thread`, the agent tools of
    `Agents`, the Claude Code session tools and the interpretation's tools, and whose plugins are
    the owner's skills root `owner_plugin_dir`; then it restores the brain from the saved state.
    It reads the parts of `CoreBuilder` and `ToolsBuilder`; its wiring lambdas read the brain, the
    turn controller and the speech parts at call time.
    """

    def __init__(self, config: JarvisConfig, voice: bool, machine: Machine):
        self._config = config
        self._voice = voice
        self._machine = machine

    def build(self, parts: AppParts):
        """Sets the mind's parts.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` and `ToolsBuilder` set.
        """
        config = self._config
        memory = parts.memory
        notes = Notes(
            config.paths.data_dir / "memory",
            config.owner_skills_dir,
            config.memory_file.max_chars,
            now=lambda: parts.time_sense.local(time.time()).replace(tzinfo=None),
        )
        interpretations = config.experimental.interpretation.enabled
        parts.interpretation_runs = (
            InterpretationRuns(
                config,
                parts.gateway,
                memory,
                notes,
                parts.prompts,
                parts.owner,
                parts.time_sense,
                lambda: parts.brain.reflector.start(),
                parts.bus.publish,
                partial(OsaRunner().run, "open"),
            )
            if interpretations
            else None
        )
        interpretation_tools, interpretation_sections = (
            ([], [])
            if parts.interpretation_runs is None
            else (parts.interpretation_runs.tools, [parts.interpretation_runs.prompt_section])
        )
        parts.intentions = Intentions(
            memory.database,
            publish=parts.bus.publish,
            parse=lambda text: parts.brain.personality.time.parse(text),
            local=lambda ts: parts.brain.personality.time.local(ts),
            told=lambda keys: parts.notices.told_keys(keys),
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
            machine = self._machine
            if "transcribe" in (config.ui.global_keys or {}) and machine.typer is not None:
                badge = machine.badge
                parts.transcription = Transcription(
                    parts.bus,
                    lambda: parts.speech_in,
                    machine.typer,
                    None if badge is None else badge(config.paths.data_dir / "badge.json"),
                    lambda: parts.listening.mute_for_transcription(),
                )
        elif config.ui.typed_as_spoken:
            parts.listening = TextListening()
        parts.notices = Notices(memory.notices, parts.bus)
        parts.agents = Agents(
            config.agents,
            config.paths,
            parts.gateway,
            parts.bus,
            parts.owner,
            parts.prompts,
            parts.skills,
            StandingSections(
                notes,
                default_preferences_path(config.paths.config_dir, config.personality.preset),
                parts.owner,
            ),
            parts.access,
            parts.mac.tools,
            lambda: parts.brain.responder.origin[0],
            config.listen.name,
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
                    Preset(preset_path(config.paths.config_dir, config.personality.preset)).aliases,
                ),
                ReflexFeatures(),
                ReflexPhrases(reflex_path(config.paths.config_dir, config.personality.preset)),
                lambda: parts.time_sense.local(time.time()),
                GATE_THRESHOLD,
                CLASS_THRESHOLD,
                random.Random(),
            )
            if config.reflex.enabled and parts.embedder is not None
            else None
        )
        parts.brain = Brain(
            config,
            parts.gateway,
            memory,
            parts.bus,
            parts.owner,
            lambda: parts.speech_out.unplayed_s(),
            access=parts.access,
            tool_summary="\n".join(
                [
                    *parts.mac.summary(),
                    AgentTools.SUMMARY,
                    *([] if parts.sessions is None else [SessionTools.SUMMARY]),
                    *(
                        f"- {name}: the tools of the {name} server."
                        for name in config.responder.mcp_servers
                        if config.claude.permissions == "auto"
                    ),
                ]
            ),
            notes=notes,
            intentions=parts.intentions,
            listening=parts.listening,
            notices=parts.notices,
            extra=[
                *parts.mac.tools(),
                *self_tools.tools,
                *RecordTools(memory.turns, lambda: parts.brain.responder.origin).tools,
                *LexiconTools(parts.lexicon).tools,
                *OwnerTools(parts.owner, parts.lexicon).tools,
                *parts.intentions.tools(),
                *ThreadTools(notes, interpretations=interpretations).tools,
                *interpretation_tools,
                *parts.agents.tools,
                *([] if parts.sessions is None else parts.sessions.tools),
            ],
            chrome=None if parts.mac.chrome is None else parts.mac.chrome.ready,
            plugins=parts.skills.plugins(),
            reflex=parts.reflex,
            sections=interpretation_sections,
        )
        parts.skills.log_loaded()
        if parts.resume is not None:
            parts.brain.restore(parts.resume.mind, parts.resume.conversation_id)
