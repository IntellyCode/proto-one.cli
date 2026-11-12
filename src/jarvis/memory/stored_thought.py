from jarvis.contracts import Thought, ThoughtOutcome, ThoughtTarget


class StoredThought(Thought):
    """A `Thought` with its stored fate and learning labels.

    `fate_ts` is when `fate` last changed, None while the thought is `queued`, and
    `voiced_turn_id` the assistant turn that voiced it. `outcome` is the owner's reaction to the
    voiced thought and `target` what the reaction is about; both stay None until labelled.
    """

    fate_ts: float | None
    voiced_turn_id: str | None
    outcome: ThoughtOutcome | None
    target: ThoughtTarget | None
