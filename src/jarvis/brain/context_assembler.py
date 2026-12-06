import time
from collections.abc import Awaitable, Callable

from jarvis.brain.body_facts import BodyFacts
from jarvis.brain.core_layers import CoreLayers
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ConversationRecord,
    Heard,
    ListeningPort,
    SignalLine,
    SignalTag,
    TurnRecord,
)
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.thread_folder import ThreadFolder
from jarvis.memory.turn_log import TurnLog
from jarvis.personality import Personality
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import default_preferences_path
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import StandingSections
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.skills.skills import BUNDLED_PLUGIN, Skills

UNKNOWN_OWNER = "The owner's name is unknown."
WOKEN_BY_NAME = "Your name just woke you."
RENDERER = SignalRenderer()


class ContextAssembler:
    """The prompts System 1 reads: its session prompt and the context of each turn.

    Every per-turn text is paradigm lines written through `SignalRenderer`. Prompt files go to
    `<data_dir>/run/responder/`; role prompts come from the prompt library. Every session prompt
    takes its enclave from one `CoreLayers`. The line `{tool_summary}` of `responder.md` becomes
    `tool_summary`, the tool package's app lines. `listening` gives the turn's lines the
    woken-by-name line.
    """

    def __init__(
        self,
        personality: Personality,
        turns: TurnLog,
        prompts: PromptLibrary,
        owner: OwnerName,
        config: JarvisConfig,
        tool_summary: str,
        threads: ThreadFolder,
        held: Callable[[], Awaitable[list[str]]],
        listening: ListeningPort | None = None,
    ):
        self._personality = personality
        self._turns = turns
        self._prompts = prompts
        self._owner = owner
        self._tool_summary = tool_summary
        self._threads = threads
        self._held = held
        self._listening = listening
        self._typed_as_spoken = config.ui.typed_as_spoken
        self._body = BodyFacts(config)
        self._screen = config.automation.screen
        self._run_dir = config.paths.data_dir / "run"
        self._layers = CoreLayers(
            personality,
            StandingSections(
                MemoryFolder(
                    config.paths.data_dir / "memory",
                    config.owner_skills_dir,
                    config.memory_file.max_chars,
                ),
                default_preferences_path(config.paths.config_dir, config.personality.preset),
                owner,
            ),
            Skills(BUNDLED_PLUGIN, config.owner_plugin_dir),
        )
        self._said: tuple[str, dict[str, SignalLine]] = ("", {})

    async def for_turn(
        self,
        conversation_id: str,
        before: float,
        session: SessionPrompt | None,
        interruption_note: bool = True,
    ) -> TurnContext:
        """Returns the paradigm lines of context of the responder turn that starts at `before`.

        The lines come in this order. `[Said aloud]`: the spoken words of each earlier assistant
        turn the session lacks, one line per turn: a turn that started after the session's
        `opened_ts` and stays outside its `said` ids; a turn without `session` sends every
        earlier assistant turn. `[Context]`: the time block, then the previous assistant turn's
        words when it was interrupted, unless `interruption_note` is false because the message
        states them as `[Said aloud]`.

        Args:
            conversation_id: The conversation of the turn.
            before: The turn's start; the turns of the conversation before it are its past.
            session: The prompt of the session the turn goes to.
            interruption_note: Whether the interrupted answer joins the context as a note.

        Returns:
            The context lines and the assistant turn ids of their `[Said aloud]` lines.
        """
        now = time.time()
        earlier = [
            record
            for record in await self._turns.conversation(conversation_id)
            if record.t_start < before
        ]
        conversation = ConversationRecord(
            conversation_id=conversation_id,
            started_ts=earlier[0].t_start if earlier else before,
            ended_ts=None,
            n_turns=len(earlier) + 1,
            ingested_ts=None,
            captured_ts=None,
        )
        lacking = [
            record
            for record in earlier
            if record.speaker == "assistant"
            and (
                session is None
                or (record.t_start >= session.opened_ts and record.turn_id not in session.said)
            )
        ]
        lines = self._said_aloud(conversation_id, lacking)
        lines.append(_line("Context", await self._personality.time.block(now, conversation)))
        replies = [record for record in earlier if record.speaker == "assistant"]
        if interruption_note and replies and replies[-1].was_interrupted and replies[-1].text:
            lines.append(_line("Context", _interruption(replies[-1])))
        return TurnContext(
            text=RENDERER.render(lines), said_ids=[record.turn_id for record in lacking]
        )

    def speakers(self, turn: TurnRecord) -> list[str]:
        """Returns the `[Context]` lines of how the turn reached System 1.

        The lines name the channel, "The owner's name is unknown." while it is, and "Your name
        just woke you." while the listening gate reports a wake by name.
        """
        channel = "spoken" if self._spoken(turn) else "typed"
        lines = [_line("Context", f"Channel: {channel}.")]
        if self._owner.name is None:
            lines.append(_line("Context", UNKNOWN_OWNER))
        if self._listening is not None and self._listening.woken_by_name:
            lines.append(_line("Context", WOKEN_BY_NAME))
        return [RENDERER.render([line]) for line in lines]

    def speech(self, turn: TurnRecord, heard: Heard | None) -> list[str]:
        """Returns the turn's speech lines, one per run of `heard`.

        A typed run, and a typed turn without `heard`, reads `[Typed]`; every spoken run, and a
        spoken turn without `heard`, reads `[Person: owner]` with the owner's label. Under
        `ui.typed_as_spoken` every typed turn and run reads `[Person: owner]`.
        """
        if heard is not None:
            lines = [
                SignalLine(tag="Typed", label=None, text=run.text)
                if run.typed and not self._typed_as_spoken
                else SignalLine(tag="Person", label=self._owner.label, text=run.text)
                for run in heard.runs
            ]
        elif self._spoken(turn):
            lines = [SignalLine(tag="Person", label=self._owner.label, text=turn.text)]
        else:
            lines = [SignalLine(tag="Typed", label=None, text=turn.text)]
        return [RENDERER.render([line]) for line in lines]

    def _spoken(self, turn: TurnRecord) -> bool:
        """Returns whether the turn reads as spoken: a voice turn, or any turn under the switch."""
        return turn.channel == "voice" or self._typed_as_spoken

    def _said_aloud(self, conversation_id: str, replies: list[TurnRecord]) -> list[SignalLine]:
        """Returns the spoken words of each assistant turn of `replies`, one line per turn.

        Each turn's line is built once per conversation and held by turn id; a turn of another
        conversation starts a new set of lines.
        """
        if self._said[0] != conversation_id:
            self._said = (conversation_id, {})
        lines = self._said[1]
        for turn in replies:
            if turn.turn_id not in lines:
                words = " ".join(part for part in (turn.bridge_text, turn.text) if part)
                lines[turn.turn_id] = _line("Said aloud", words)
        return [lines[turn.turn_id] for turn in replies]

    async def session_prompt(
        self, job_id: str, summary: str | None, carried: list[str]
    ) -> SessionPrompt:
        """Writes the system prompt of the responder session `job_id` and returns it.

        The file holds, in order: `# Your brief` with `responder.md` (and the screen paragraph
        of `responder_screen.md` with `automation.screen` on), `# Your character` with the whole
        character essay, `# How you speak and act by default` with the shipped defaults file
        whole, `# What you remember about <owner>` with `MEMORY.md` whole, "## Threads" with the
        thread index and "## Held for later" with the open clock intentions, "## My body" and
        "## Where I live" from the running config, "## Your skills" with one line per skill of the
        owner, and, for a session that continues a conversation, "## This conversation so far"
        with `summary` and the `carried` lines word for word. Each section is left out while it is
        empty.

        Args:
            job_id: The job id of the session, the name of the file.
            summary: The summary of the conversation before `carried`, if any.
            carried: The most recent lines of the conversation, one speaker line each.

        Returns:
            The file and the time it was written.
        """
        responder = self._prompts.text("responder").strip()
        brief = responder.replace("{tool_summary}", self._tool_summary)
        parts = [f"# Your brief\n\n{brief}"]
        if self._screen:
            parts.append(self._prompts.text("responder_screen").strip())
        parts.append(f"# Your character\n\n{self.constitution()}")
        standing = self._layers.standing()
        if standing is not None:
            parts.append(standing)
        index = self._threads.index()
        if index:
            parts.append(
                "## Threads\n\nEach thread loads whole with `recall_thread`, by its name.\n\n"
                + index
            )
        held = await self._held()
        if held:
            parts.append("## Held for later\n\n" + "\n".join(held))
        parts += [self._body.body(), self._body.home()]
        skills = self._layers.skills()
        if skills is not None:
            parts.append(skills)
        path = self._run_dir / "responder" / f"{job_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n\n".join(parts) + "\n"
        if summary is not None or carried:
            text += "\n" + _conversation(summary, carried)
        path.write_text(text)
        return SessionPrompt(
            path=path, opened_ts=time.time(), summary=summary, carried=list(carried)
        )

    def constitution(self) -> str:
        """Returns the whole character essay."""
        return self._layers.enclave()


def _line(tag: SignalTag, text: str) -> SignalLine:
    return SignalLine(tag=tag, label=None, text=text)


def _interruption(reply: TurnRecord) -> str:
    """Returns the note on the interrupted `reply`: what was heard and what stayed unsaid."""
    note = f'Your previous answer was interrupted; what was heard: "{reply.text}"'
    unsaid = " ".join((reply.raw_text or "").split()[len(reply.text.split()) :])
    return f'{note}; still unsaid: "{unsaid}"' if unsaid else note


def _conversation(summary: str | None, carried: list[str]) -> str:
    lines = [
        "## This conversation so far",
        "You are in the middle of a conversation; the next message continues it.",
    ]
    if summary is not None:
        lines += ["Earlier, in summary:", summary]
    if carried:
        lines += ["Most recently, word for word:", *carried]
    return "\n".join(lines) + "\n"
