import json
from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts.records.lexicon_term import LexiconTerm
from jarvis.contracts.records.turn_record import TurnRecord
from jarvis.lexicon.curation_batch import CurationBatch
from jarvis.lexicon.curation_decision import CurationDecision
from jarvis.lexicon.curation_state import SHARED, THROUGH, THROUGH_IDS
from jarvis.lexicon.heard_turn import HeardTurn
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.memory import MemoryStore
from jarvis.memory.person_store import OWNER
from jarvis.people.display import display
from jarvis.people.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply

UNNAMED = "[Guest]"

type Context = tuple[TurnRecord, TurnRecord, list[TurnRecord]]


class CurationQuery:
    """Gathers answered turns into contexts and asks the model what it heard.

    `contexts()` reads the voice user turns from the stored watermark on, drops the ids the
    last pass recorded at that watermark, and keeps each remaining turn with its answer and the
    next two user turns. `watermark()` gives the latest start among those contexts and the ids
    of every curated turn that starts there, the stored ones included, and `ask()` sends the
    contexts to the curation model and returns its decisions.
    """

    def __init__(
        self,
        store: MemoryStore,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        owner: OwnerName,
        config: JarvisConfig,
        matcher: LexiconMatcher,
        cwd: Path,
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._prompts = prompts
        self._owner = owner
        self._config = config.lexicon
        self._matcher = matcher
        self._cwd = cwd
        self._through = 0.0
        self._seen: set[str] = set()

    async def contexts(self) -> list[Context]:
        """Returns the answered user turns from the stored watermark on, with their context."""
        through = float(await self._store.kv.get(THROUGH) or 0.0)
        seen = set(json.loads(await self._store.kv.get(THROUGH_IDS) or "[]"))
        self._through = through
        self._seen = seen
        turns = await self._store.turns.since(through, inclusive=True)
        return await self._contexts([turn for turn in turns if turn.turn_id not in seen])

    def watermark(self, contexts: list[Context]) -> tuple[float, list[str]]:
        """Returns the latest start of `contexts` and the ids of every curated turn there.

        The ids stored at that start by the last pass join this pass's ids.
        """
        latest = max(turn.t_start for turn, _, _ in contexts)
        ids = {turn.turn_id for turn, _, _ in contexts if turn.t_start == latest}
        if latest == self._through:
            ids |= self._seen
        return latest, sorted(ids)

    async def ask(self, contexts: list[Context], run_id: str) -> list[CurationDecision]:
        """Sends `contexts` to the curation model and returns the decisions it reads."""
        terms = await self._store.lexicon.terms(SHARED, ["known", "active", "retired"])
        names = {
            person.person_id: f"[Person: {person.name}]" if person.name else f"[{display(person)}]"
            for person in await self._store.persons.persons()
        }
        names[OWNER] = f"[Person: {self._owner.label}]"
        text, _ = await self._gateway.ask_once(
            "sleep_light",
            self._prompt(contexts, names, terms),
            self._prompts.file("lexicon_curate"),
            self._cwd,
            self._config.curate_budget_usd,
            effort="low",
            job_id=run_id,
        )
        return JsonReply.parse(text, CurationBatch).decisions

    async def _contexts(self, turns: list[TurnRecord]) -> list[Context]:
        ids = {turn.turn_id for turn in turns}
        contexts: list[Context] = []
        for conversation_id in dict.fromkeys(turn.conversation_id for turn in turns):
            conversation = await self._store.turns.on_record(conversation_id)
            for i, turn in enumerate(conversation):
                later = conversation[i + 1 :]
                answer = next((other for other in later if other.speaker == "assistant"), None)
                if turn.turn_id in ids and answer is not None:
                    users = [other for other in later if other.speaker == "user"]
                    contexts.append((turn, answer, users[:2]))
        return contexts

    def _prompt(
        self, contexts: list[Context], names: dict[str, str], terms: list[LexiconTerm]
    ) -> str:
        cited = {
            term.term_id: term
            for _, answer, _ in contexts
            for term in self._matcher.mentions(answer.text)
        }
        candidates = [term for term in terms if term.state == "active"]
        candidates += [term for term in cited.values() if term.state == "known"]
        blocks = []
        for turn, answer, later in contexts:
            applied = "; ".join(
                f"{correction.raw_span} -> {correction.term} ({correction.method})"
                for correction in turn.corrections
            )
            lines = [
                f"[Context]: turn {turn.turn_id} of conversation {turn.conversation_id}; "
                f"corrections applied: {applied or 'none'}; corrected text: {turn.text}",
                f"{names.get(HeardTurn.speaker(turn), UNNAMED)}: {HeardTurn.raw(turn)}",
                f"[Said aloud]: {answer.text}",
            ]
            lines += [
                f"{names.get(HeardTurn.speaker(other), UNNAMED)}: {other.text}" for other in later
            ]
            blocks.append("\n".join(lines))
        terms = ", ".join(sorted(term.term for term in candidates))
        return f"[Context]: canonical terms: {terms}\n\n" + "\n\n".join(blocks)
