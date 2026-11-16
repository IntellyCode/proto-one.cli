from jarvis.sdk.reply_model import ReplyModel


class StanceDraft(ReplyModel):
    """One position of Jarvis on a topic proposed by the ingest query, with its evidence refs.

    `speaker_id` and `subject_id` name the person who raised the topic and the person it concerns,
    `visibility` is `private` or `shared`. The reply writes the labels of the transcript;
    `PersonLabels` replaces them by person ids.
    """

    topic: str
    text: str
    confidence: float
    evidence_refs: list[str] = []
    source_turn_ids: list[str] = []
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: str = "shared"
