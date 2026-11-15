from jarvis.config.reflection_config import ReflectionConfig
from jarvis.contracts import Memory
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.stored_thought import StoredThought
from jarvis.memory.thought_repository import ThoughtStore
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName

GOOD = ("welcomed", "taken_up")
BAD = ("waved_off", "rejected")
GROUPS = ("Good", "Bad", "Missed")


class Calibration:
    """System 2's calibration parts of its session prompt, built from what the owner reacted to.

    `blocks()` returns up to two parts. The rules part lists the active `reflection` principles and
    candidates, the rules the owner's reactions taught, best-supported first. The calibration part
    holds the bar line and the worked cases. The bar line counts the last `reflection.bar_window`
    second thoughts that were voiced or declined: those the owner welcomed or took up, those he
    waved off as unneeded, and the wrong ones, which are the thoughts he rejected and the thoughts
    the quick self declined; it ends with the number of times he corrected the quick self in the
    same stretch where System 2 passed nothing. The cases are the most recent good thoughts
    (welcomed or taken up), bad thoughts (waved off or rejected) and missed corrections,
    `max_cases` in all, each with the thought, the words the quick self spoke and the owner's
    reaction.
    """

    def __init__(
        self,
        thoughts: ThoughtStore,
        turns: TurnLog,
        memories: MemoryRepository,
        config: ReflectionConfig,
        owner: OwnerName,
    ):
        self._thoughts = thoughts
        self._turns = turns
        self._memories = memories
        self._config = config
        self._owner = owner

    async def blocks(self) -> list[str]:
        """Returns the rules part and the calibration part, each present when it has content."""
        owner = self._owner.label
        stored = await self._memories.by_kind(["preference", "lesson"])
        parts = []
        if rules := _rules(stored, self._config.max_rules):
            lines = [f"- {_rule_line(rule)}" for rule in rules]
            parts.append(f"## What {owner} told you about your judgement\n" + "\n".join(lines))
        recent = await self._thoughts.recent(self._config.bar_window)
        counted = [
            thought
            for thought in recent
            if thought.level == "second" and thought.fate in ("voiced", "declined")
        ]
        since = min((thought.created_ts for thought in counted), default=0.0)
        observations = [memory for memory in stored if memory.attrs["stage"] == "observation"]
        missed = [
            memory
            for memory in observations
            if memory.attrs.get("target") == "missed" and memory.created_ts >= since
        ]
        if counted or missed:
            body = [bar_line(counted, len(missed), owner)]
            if cases := await self._cases(counted, missed, observations):
                body += ["", "Worked cases:", *cases]
            parts.append("## Your calibration\n" + "\n".join(body))
        return parts

    async def _cases(
        self, counted: list[StoredThought], missed: list[Memory], observations: list[Memory]
    ) -> list[str]:
        each = self._config.max_cases // len(GROUPS)
        quotes = {
            memory.attrs["thought_id"]: memory.attrs["quote"]
            for memory in sorted(observations, key=lambda memory: memory.created_ts)
            if memory.attrs.get("thought_id") is not None
        }
        cases = []
        for label, outcomes in (("Good", GOOD), ("Bad", BAD)):
            chosen = [thought for thought in counted if thought.outcome in outcomes][:each]
            for thought in chosen:
                cases.append(await self._case(label, thought, quotes.get(thought.thought_id)))
        owner = self._owner.label
        newest = sorted(missed, key=lambda memory: memory.created_ts, reverse=True)[:each]
        cases += [
            f'- Missed: {owner} corrected the quick self with "{memory.attrs["quote"]}" and '
            "you passed nothing."
            for memory in newest
        ]
        return [case for case in cases if case is not None]

    async def _case(self, label: str, thought: StoredThought, quote: str | None) -> str | None:
        spoken = await self._turns.get(thought.voiced_turn_id)
        if quote is None:
            quote = await self._next_words(thought)
        if spoken is None or quote is None:
            return None
        return (
            f'- {label}: you passed "{thought.text}"; the quick self said "{spoken.text}"; '
            f'{self._owner.label} answered "{quote}" ({thought.outcome}, about {thought.target}).'
        )

    async def _next_words(self, thought: StoredThought) -> str | None:
        """Returns the owner's next words after the thought's turn.

        The turns read are the conversation's turns on the record.
        """
        turns = await self._turns.on_record(thought.conversation_id)
        ids = [turn.turn_id for turn in turns]
        if thought.voiced_turn_id not in ids:
            return None
        after = turns[ids.index(thought.voiced_turn_id) + 1 :]
        return next((turn.text for turn in after if turn.speaker == "user"), None)


def bar_line(counted: list[StoredThought], missed: int, owner: str) -> str:
    """Returns the sentence that counts `counted` thoughts by outcome and the `missed` count."""
    voiced = [thought for thought in counted if thought.fate == "voiced"]
    good = sum(thought.outcome in GOOD for thought in voiced)
    waved = sum(thought.outcome == "waved_off" for thought in voiced)
    rejected = sum(thought.outcome == "rejected" for thought in voiced)
    declined = len(counted) - len(voiced)
    silent = len(voiced) - good - waved - rejected
    return (
        f"Of your last {len(counted)} thoughts, {owner} welcomed or took up {good} and waved off "
        f"{waved} as unneeded; {rejected + declined} were wrong ({rejected} rejected by {owner}, "
        f"{declined} declined by the quick self); {silent} drew no clear reaction. In the same "
        f"stretch {owner} corrected the quick self {missed} times where you passed nothing."
    )


def _rules(stored: list[Memory], max_rules: int) -> list[Memory]:
    rules = [
        memory
        for memory in stored
        if memory.attrs["stage"] in ("principle", "candidate")
        and "reflection" in memory.attrs["scope_tags"]
        and not memory.attrs.get("flagged")
    ]
    return sorted(rules, key=lambda memory: -memory.confidence)[:max_rules]


def _rule_line(rule: Memory) -> str:
    suffix = " (provisional)" if rule.attrs["stage"] == "candidate" else ""
    return f"{rule.text}{suffix}"
