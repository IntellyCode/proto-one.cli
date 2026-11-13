from collections.abc import Callable
from typing import get_args

from loguru import logger

from jarvis.character.appraisal_batch import AppraisalBatch
from jarvis.character.concern_list import ConcernList
from jarvis.character.plays_along_batch import PlaysAlongBatch
from jarvis.character.trait_export import LIVE_STAGES
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Appraisal,
    AppraisalDraft,
    HumourAttempt,
    Memory,
    SignalLine,
    Trait,
    TraitFamily,
    TurnRecord,
    TurnSignal,
    WorkerTaskRecord,
)
from jarvis.contracts.records.appraisal import SALIENCE_FACTOR
from jarvis.ids import new_id
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.signals.signal_renderer import SignalRenderer

SIGNAL_SOURCE = {
    "praise": "denis_explicit",
    "frustration": "denis_explicit",
    "laughter": "denis_explicit",
    "engaged_followup": "denis_inferred",
    "interruption": "denis_inferred",
    "repair_request": "denis_inferred",
}
SELF_WEIGHT = 0.2
FAMILIES = frozenset(get_args(TraitFamily))


class AppraisePass:
    """Appraises one ended conversation in one Sonnet query at effort low, role `personality`.

    A Haiku query under role `verifier` first labels the owner playing along: for every humour
    attempt still unlabelled or neutral whose next user turn carries `engaged_followup`, it names
    the attempts the owner plays along with, and those become `landed`. The main query then reads
    the concern list, the live traits, the transcript with turn ids and each turn's signals,
    humour attempts and injected traits, the lessons observations of the conversation by id and
    its finished worker tasks, and returns an `AppraisalBatch`. Code keeps a draft only when its
    `source_ref` is a turn of the conversation or one of its finished tasks and its quote, when
    set, appears in that turn or task; it then keeps at most
    `appraisal.max_per_conversation`. An appraisal of a turn carries as `signal_ids` the owner
    signals of that turn and, for an assistant turn, of the user turn after it. Its weight is the
    largest source weight of those signals times their confidence, `SELF_WEIGHT` for an assistant
    turn without them, and `own_conversation` for the remaining turns; a task appraisal weighs
    `worker_result`. The salience factor multiplies every weight. The appraisals, the played-along
    labels and the conversation's watermark `character.appraised.<id>` commit in one
    `pass_scope`; a conversation with a watermark is skipped.

    Turns spoken off the record are left out.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        concerns: ConcernList,
        owner: OwnerName,
        config: JarvisConfig,
        now: Callable[[], float],
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._prompts = prompts
        self._concerns = concerns
        self._config = config.character
        self._model = config.claude.roles["personality"]
        self._owner = owner
        self._cwd = (config.paths.data_dir / "run" / "personality").resolve()
        self._now = now

    async def run(self, conversation_id: str) -> list[Appraisal]:
        """Appraises the conversation and returns the stored appraisals.

        A conversation already appraised, or a pass refused by the daily `personality` budget,
        returns an empty list with no query.
        """
        key = f"character.appraised.{conversation_id}"
        if await self._store.kv.get(key) is not None:
            return []
        if not await self._gateway.allows("personality"):
            logger.info("Personality budget spent; {} stays unappraised", conversation_id)
            return []
        personality = self._store.personality
        turns = await self._store.turns.on_record(conversation_id)
        if not turns:
            logger.info("Conversation {} was off the record; nothing ingested", conversation_id)
            await self._store.kv.set(key, str(self._now()))
            return []
        turn_ids = [turn.turn_id for turn in turns]
        signals = await personality.signals(turn_ids)
        attempts = await personality.attempts(turn_ids)
        played = await self._plays_along(turns, signals, attempts)
        traits = await personality.traits(list(LIVE_STAGES))
        tasks = [
            task
            for task in await self._store.tasks.for_conversation(
                conversation_id, turns[0].t_start, turns[-1].t_end
            )
            if task.status == "done"
        ]
        observations = [
            memory
            for memory in await self._store.memories.by_kind(["lesson", "preference"])
            if memory.attrs.get("stage") == "observation" and memory.attrs["turn_id"] in turn_ids
        ]
        concerns = await self._concerns.concerns()
        text, result = await self._gateway.ask_once(
            "personality",
            self._prompt(
                await self._concerns.render(),
                traits,
                turns,
                signals,
                attempts,
                observations,
                tasks,
            ),
            self._prompts.file("personality_appraise"),
            self._cwd,
            self._config.appraise_budget_usd,
            effort="low",
            job_id=conversation_id,
        )
        batch = JsonReply.parse(text, AppraisalBatch)
        live = {trait.trait_id: trait.family for trait in traits}
        appraisals = []
        for draft in batch.appraisals:
            appraisal = self._appraisal(draft, turns, signals, tasks, concerns, live)
            if appraisal is not None:
                appraisals.append(appraisal)
        appraisals = appraisals[: self._config.appraisal["max_per_conversation"]]
        async with self._store.pass_scope(None, None, kv={key: str(self._now())}) as scope:
            for turn_id in played:
                await scope.personality.label_attempts(turn_id, "landed")
            await scope.personality.append_appraisals(appraisals)
        logger.info(
            "Appraised {}: {} appraisals (USD {})", conversation_id, len(appraisals),
            result.cost_usd,
        )
        return appraisals

    async def _plays_along(
        self, turns: list[TurnRecord], signals: list[TurnSignal], attempts: list[HumourAttempt]
    ) -> list[str]:
        """Returns the humour turns the owner plays along with, labelled by one Haiku query.

        A candidate is an assistant turn with a humour attempt whose outcome is unlabelled or
        `neutral`, whose next user turn carries `engaged_followup`. No candidate, or a spent
        `verifier` budget, returns an empty list with no query. The turn ids of the candidates the
        label names are marked `landed` on the attempts it returns.
        """
        engaged = {signal.turn_id for signal in signals if signal.signal == "engaged_followup"}
        outcomes = {attempt.turn_id: attempt.outcome for attempt in attempts}
        candidates: list[tuple[TurnRecord, TurnRecord]] = []
        for turn in turns:
            if turn.speaker != "assistant" or turn.turn_id not in outcomes:
                continue
            if outcomes[turn.turn_id] not in (None, "neutral"):
                continue
            after = [t for t in turns if t.speaker == "user" and t.t_start > turn.t_start]
            if after and after[0].turn_id in engaged:
                candidates.append((turn, after[0]))
        if not candidates:
            return []
        conversation_id = turns[0].conversation_id
        if not await self._gateway.allows("verifier"):
            logger.info("Verifier budget spent; {} keeps its engaged attempts neutral",
                        conversation_id)
            return []
        text, _ = await self._gateway.ask_once(
            "verifier",
            self._plays_along_prompt(candidates),
            self._prompts.file("personality_plays_along"),
            self._cwd,
            self._config.appraise_budget_usd,
            effort="low",
            job_id=conversation_id,
        )
        try:
            batch = JsonReply.parse(text, PlaysAlongBatch)
        except ValueError:
            logger.warning("Plays-along label of {} has no usable reply", conversation_id)
            return []
        allowed = {turn.turn_id for turn, _ in candidates}
        played = list(dict.fromkeys(turn_id for turn_id in batch.plays_along
                                    if turn_id in allowed))
        for attempt in attempts:
            if attempt.turn_id in played:
                attempt.outcome = "landed"
        logger.info("Plays along in {}: {} of {} engaged attempts", conversation_id,
                    len(played), len(candidates))
        return played

    def _plays_along_prompt(self, candidates: list[tuple[TurnRecord, TurnRecord]]) -> str:
        lines = [
            SignalLine(
                tag="Context",
                label=None,
                text="Each humorous turn of mine is followed by what the owner said next.",
            )
        ]
        for turn, after in candidates:
            lines.append(
                SignalLine(tag="Said aloud", label=None, text=f"[{turn.turn_id}] {turn.text}")
            )
            lines.append(SignalLine(tag="Person", label=self._owner.label, text=after.text))
        return SignalRenderer().render(lines)

    @staticmethod
    def validated(
        draft: AppraisalDraft, evidence: str, concerns: dict[str, str], live: dict[str, str]
    ) -> AppraisalDraft | None:
        """Returns `draft` cleaned against its evidence, or None when it fails a check.

        A draft fails when its quote is absent from `evidence`, its salience lies outside 1..3, its
        elegance outside -2..2, or it names no known concern. Unknown concern ids leave; a
        `norm_commit_id` outside the Commitments becomes None; a bearing item stays when its
        family is a trait family, its sign is 1 or -1 and its direction is set. Its `trait_id`
        stays when `live`, the live traits' families by id, gives it the item's family, and
        becomes None when `live` gives another family or none; the draft's `humour_type` joins a
        `humour_finds_funny` item.
        """
        if draft.quote is not None and _normal(draft.quote) not in _normal(evidence):
            return None
        if draft.salience not in SALIENCE_FACTOR:
            return None
        if draft.elegance is not None and not -2 <= draft.elegance <= 2:
            return None
        concern_ids = [concern for concern in draft.concern_ids if concern in concerns]
        if not concern_ids:
            return None
        bearing = []
        for item in draft.bearing:
            if (
                item.get("family") in FAMILIES
                and item.get("sign") in (1, -1)
                and isinstance(item.get("direction"), str)
                and item["direction"].strip()
            ):
                named = item.get("trait_id")
                trait_id = named if live.get(named) == item["family"] else None
                cleaned = {
                    "family": item["family"],
                    "trait_id": trait_id,
                    "direction": item["direction"].strip(),
                    "sign": item["sign"],
                }
                if item["family"] == "humour_finds_funny" and draft.humour_type is not None:
                    cleaned["humour_type"] = draft.humour_type
                bearing.append(cleaned)
        norm_commit_id = draft.norm_commit_id
        if norm_commit_id is not None and not norm_commit_id.startswith("K-commit-"):
            norm_commit_id = None
        return draft.model_copy(
            update={
                "quote": draft.quote,
                "concern_ids": concern_ids,
                "norm_commit_id": norm_commit_id,
                "bearing": bearing,
            }
        )

    def _appraisal(
        self,
        draft: AppraisalDraft,
        turns: list[TurnRecord],
        signals: list[TurnSignal],
        tasks: list[WorkerTaskRecord],
        concerns: dict[str, str],
        live: dict[str, str],
    ) -> Appraisal | None:
        by_id = {turn.turn_id: turn for turn in turns}
        task = next((task for task in tasks if task.task_id == draft.source_ref), None)
        weights = self._config.appraisal["source_weight"]
        signal_ids: list[str] = []
        if draft.source_ref in by_id:
            turn = by_id[draft.source_ref]
            evidence = turn.text
            reacting = {turn.turn_id}
            if turn.speaker == "assistant":
                after = [t for t in turns if t.t_start > turn.t_start and t.speaker == "user"]
                reacting |= {after[0].turn_id} if after else set()
            owner = [
                signal
                for signal in signals
                if signal.turn_id in reacting and signal.signal in SIGNAL_SOURCE
            ]
            signal_ids = [f"{signal.turn_id}:{signal.signal}" for signal in owner]
            if owner:
                source = max(
                    weights[SIGNAL_SOURCE[signal.signal]] * signal.confidence for signal in owner
                )
            elif turn.speaker == "assistant":
                source = SELF_WEIGHT
            else:
                source = weights["own_conversation"]
            source_kind = "conversation"
        elif task is not None:
            evidence = f"{task.question}\n{task.speech or ''}\n{task.detail or ''}"
            source = weights["worker_result"]
            source_kind = "worker_result"
        else:
            logger.warning("Appraisal of absent source {} dropped", draft.source_ref)
            return None
        cleaned = self.validated(draft, evidence, concerns, live)
        if cleaned is None:
            logger.warning("Appraisal of {} failed validation", draft.source_ref)
            logger.debug(
                "Appraisal of {} failed validation: {}", draft.source_ref, draft.quote
            )
            return None
        return Appraisal(
            **cleaned.model_dump(exclude={"humour_type", "prediction_id", "prediction_outcome"}),
            appraisal_id=new_id("A"),
            ts=self._now(),
            source_kind=source_kind,
            conversation_id=turns[0].conversation_id,
            prediction_id=None,
            prediction_outcome=None,
            signal_ids=signal_ids,
            weight=source * SALIENCE_FACTOR[cleaned.salience],
            model=self._model,
            effort="low",
            run_id=turns[0].conversation_id,
        )

    def _prompt(
        self,
        concerns: str,
        traits: list[Trait],
        turns: list[TurnRecord],
        signals: list[TurnSignal],
        attempts: list[HumourAttempt],
        observations: list[Memory],
        tasks: list[WorkerTaskRecord],
    ) -> str:
        lines = [SignalLine(tag="Context", label=None, text=f"My concerns:\n{concerns}")]
        lines += [
            SignalLine(
                tag="Context",
                label=None,
                text=f"My trait [{trait.trait_id}], {trait.family} ({trait.stage}, strength "
                f"{trait.strength:.2f}): {trait.text}",
            )
            for trait in traits
        ]
        trait_ids = {trait.trait_id for trait in traits}
        for turn in turns:
            text = f"[{turn.turn_id}] {turn.text}"
            if turn.speaker == "user":
                lines.append(SignalLine(tag="Person", label=self._owner.label, text=text))
            else:
                lines.append(SignalLine(tag="Said aloud", label=None, text=text))
            notes = []
            names = [signal.signal for signal in signals if signal.turn_id == turn.turn_id]
            if names:
                notes.append(f"signals {', '.join(names)}")
            for attempt in attempts:
                if attempt.turn_id == turn.turn_id:
                    outcome = attempt.outcome or "unlabelled"
                    notes.append(f"humour attempt {attempt.type} ({outcome})")
            injected = [i for i in turn.injected_ids if i in trait_ids]
            if injected:
                notes.append(f"traits in context {', '.join(injected)}")
            if notes:
                lines.append(
                    SignalLine(
                        tag="Context", label=None, text=f"Turn {turn.turn_id}: {'; '.join(notes)}."
                    )
                )
        lines += [
            SignalLine(
                tag="Memory",
                label=None,
                text=f"[{memory.id}] {memory.kind} from turn {memory.attrs['turn_id']}: "
                f"{memory.text}",
            )
            for memory in observations
        ]
        lines += [
            SignalLine(
                tag="Task",
                label=None,
                text=f"[{task.task_id}] finished. Question: {task.question}\n"
                f"Answer: {task.speech or task.detail or ''}",
            )
            for task in tasks
        ]
        return SignalRenderer().render(lines)


def _normal(text: str) -> str:
    return " ".join(text.lower().strip(" \"'“”‘’").split())
