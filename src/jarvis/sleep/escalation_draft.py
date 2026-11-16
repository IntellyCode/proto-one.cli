from jarvis.sdk.reply_model import ReplyModel


class EscalationDraft(ReplyModel):
    """One item the ingest query flags for deep reasoning by Opus, with the reason it needs it."""

    question: str
    reason: str
